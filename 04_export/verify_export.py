#!/usr/bin/env python3
"""Independent Stage 4 QA verifier for the Shopify product export.

Read-only against upstream research, content, images, the CSV builder, the
import CSV, and the image manifest. The image-base-url smoke test writes only
inside a temporary directory.

Exit 0 when every hard check passes. Exit 1 when any hard check fails.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

OFFICIAL_PET_TAXONOMY = {
    "Animals & Pet Supplies > Pet Supplies > Cat Supplies > Cat Litter > Cat Litter Boxes",
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Water Fountains",
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Automatic Feeders",
    "Animals & Pet Supplies > Pet Supplies > Pet Collars & Harnesses > Harnesses",
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Slow Feeder Bowls",
}

PLACEHOLDER_HOSTS = {"cdn.morrowpet.com", "example.com", "cdn.example.com", "localhost"}

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "04_export" / "shopify_products_import.csv"
MANIFEST_PATH = ROOT / "04_export" / "image_manifest.json"
PLAN_PATH = ROOT / "01_research" / "top5_seo_plan.json"
CONTENT_DIR = ROOT / "02_content"
IMAGES_DIR = ROOT / "03_images"
PROMPTS_PATH = IMAGES_DIR / "image_prompts.json"
BUILDER_PATH = ROOT / "04_export" / "build_shopify_csv.py"

CANONICAL_HEADERS = [
    "Handle",
    "Title",
    "Body (HTML)",
    "Vendor",
    "Product Category",
    "Type",
    "Tags",
    "Published",
    "Option1 Name",
    "Option1 Value",
    "Option2 Name",
    "Option2 Value",
    "Option3 Name",
    "Option3 Value",
    "Variant SKU",
    "Variant Grams",
    "Variant Inventory Tracker",
    "Variant Inventory Qty",
    "Variant Inventory Policy",
    "Variant Fulfillment Service",
    "Variant Price",
    "Variant Compare At Price",
    "Variant Requires Shipping",
    "Variant Taxable",
    "Variant Barcode",
    "Image Src",
    "Image Position",
    "Image Alt Text",
    "Gift Card",
    "SEO Title",
    "SEO Description",
    "Variant Image",
    "Variant Weight Unit",
    "Variant Tax Code",
    "Cost per item",
    "Included / United States",
    "Price / United States",
    "Compare At Price / United States",
    "Status",
]

PRODUCT_LEVEL_FIELDS = [
    "Title",
    "Body (HTML)",
    "Vendor",
    "Product Category",
    "Type",
    "Tags",
    "Published",
    "Option1 Name",
    "Option2 Name",
    "Option3 Name",
    "Gift Card",
    "SEO Title",
    "SEO Description",
    "Status",
]

PRIMARY_NONEMPTY_FIELDS = [
    "Title",
    "Body (HTML)",
    "Vendor",
    "Product Category",
    "Type",
    "Tags",
    "SEO Title",
    "SEO Description",
]

VARIANT_COLUMNS = [
    "Option1 Value",
    "Option2 Value",
    "Option3 Value",
    "Variant SKU",
    "Variant Grams",
    "Variant Inventory Tracker",
    "Variant Inventory Qty",
    "Variant Inventory Policy",
    "Variant Fulfillment Service",
    "Variant Price",
    "Variant Compare At Price",
    "Variant Requires Shipping",
    "Variant Taxable",
    "Variant Barcode",
    "Variant Image",
    "Variant Weight Unit",
    "Variant Tax Code",
    "Cost per item",
    "Price / United States",
    "Compare At Price / United States",
]

# Identity columns distinguish an image-only continuation row from a variant row.
# Other variant columns must then also be empty on an image-only row.
VARIANT_IDENTITY = [
    "Option1 Value",
    "Option2 Value",
    "Option3 Value",
    "Variant SKU",
    "Variant Price",
]

IMAGE_COLUMNS = ["Image Src", "Image Position", "Image Alt Text"]

HANDLE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PRICE_MIN = Decimal("25.00")
PRICE_MAX = Decimal("80.00")
IMAGE_BASE_URL = "https://qa-test.example.com/media/"

BRAND_TERMS = [
    "Litter-Robot",
    "Veken",
    "PETLIBRO",
    "Catit",
    "PetSafe",
    "Ruffwear",
    "Easy Walk",
    "Outward Hound",
    "Fun Feeder",
    "Slo-Bowl",
    "2 Hounds",
    "Freedom No-Pull",
    "Julius-K9",
    "Amazon",
    "Chewy",
    "Fellow",
    "Tushy",
    "Dyson",
    "Apple",
    "Stanley",
]

CLAIM_TERMS = [
    "FDA approved",
    "vet approved",
    "vet recommended",
    "vet prescribed",
    "antimicrobial",
    "antibacterial",
    "sterilizes",
    "kills bacteria",
    "cures",
    "heals",
    "prevents kidney",
    "prevents UTI",
    "prevents bloat",
    "prevents GDV",
    "prevents tracheal",
    "treats obesity",
    "treats disease",
    "treats diabetes",
    "orthopedic",
    "100% odor free",
    "100% jam proof",
    "stops pulling instantly",
    "choke-proof",
]

# Locks whole-word / phrase behavior so a broken regex cannot report a false zero.
REGEX_FIXTURES = [
    ("Litter-Robot", "The Litter-Robot is large", True),
    ("Litter-Robot", "litter robot", False),
    ("cures", "this cures dehydration", True),
    ("cures", "securely fastened", False),
    ("cures", "secures the lid", False),
    ("Easy Walk", "an Easy Walk harness", True),
    ("Easy Walk", "easy daily walk", False),
    ("100% odor free", "leaves the pan 100% odor free today", True),
    ("100% odor free", "100% odorfree", False),
    ("100% jam proof", "called 100% jam proof online", True),
    ("2 Hounds", "the 2 Hounds design", True),
    ("choke-proof", "a choke-proof collar", True),
    ("Apple", "pineapple slice", False),
    ("Apple", "an Apple watch", True),
    ("prevents kidney", "prevents kidney disease", True),
    ("Arm & Hammer", "use Arm & Hammer baking soda", True),
    ("Amazon", "sold by Amazon", True),
]


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def filled_columns(row: dict, columns: list[str]) -> list[str]:
    return [column for column in columns if row[column] != ""]


def compile_term(term: str) -> re.Pattern[str]:
    parts = [part for part in term.split() if part]
    body = r"\s+".join(re.escape(part) for part in parts)
    return re.compile(rf"\b{body}\b", re.IGNORECASE)


def collect_plan_terms(plan: dict) -> list[str]:
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            values = node.get("forbidden_terms_to_avoid")
            if isinstance(values, list):
                found.extend(str(item) for item in values if str(item).strip())
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(plan)
    return found


def union_terms(plan_terms: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for term in plan_terms + BRAND_TERMS + CLAIM_TERMS:
        key = " ".join(term.split()).casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(" ".join(term.split()))
    return ordered


def iter_json_strings(node, path: str):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from iter_json_strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from iter_json_strings(value, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def excerpt(text: str, start: int, end: int) -> str:
    left = max(0, start - 28)
    right = min(len(text), end + 28)
    snippet = text[left:right].replace("\n", " ")
    return snippet


def read_png_ihdr(path: Path) -> tuple[int | None, int | None, str | None]:
    try:
        with path.open("rb") as handle:
            signature = handle.read(8)
            length_bytes = handle.read(4)
            chunk_type = handle.read(4)
            dimensions = handle.read(8)
    except OSError as exc:
        return None, None, str(exc)
    if signature != PNG_SIGNATURE:
        return None, None, "PNG signature mismatch"
    if len(length_bytes) != 4 or chunk_type != b"IHDR":
        return None, None, "IHDR chunk missing"
    chunk_length = struct.unpack(">I", length_bytes)[0]
    if chunk_length < 8 or len(dimensions) != 8:
        return None, None, "IHDR dimensions truncated"
    width, height = struct.unpack(">II", dimensions)
    return width, height, None


def image_src_parts(src: str) -> tuple[str | None, str | None]:
    parts = [part for part in urllib.parse.urlparse(src).path.split("/") if part]
    if len(parts) < 2:
        return None, None
    return parts[-2], parts[-1]


def has_malformed_double_slash(url: str) -> bool:
    if url.startswith("https://"):
        remainder = url[len("https://") :]
    elif url.startswith("http://"):
        remainder = url[len("http://") :]
    else:
        remainder = url
    return "//" in remainder


def parse_money(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def snapshot_mtimes(paths: list[Path]) -> dict[str, int]:
    stamped: dict[str, int] = {}
    for path in paths:
        if path.exists():
            stamped[str(path)] = path.stat().st_mtime_ns
    return stamped


class Domain:
    def __init__(self, number: int, title: str):
        self.number = number
        self.title = title
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool, summary: str, details: list[str] | None = None) -> None:
        self.checks.append(
            {
                "name": name,
                "pass": ok,
                "summary": summary,
                "details": details or [],
            }
        )

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check["pass"] for check in self.checks)


def parse_csv(domain: Domain) -> tuple[list[str], list[dict]] | None:
    if not CSV_PATH.is_file():
        domain.add("D1.PARSE", False, f"missing {CSV_PATH.as_posix()}")
        return None
    raw_bytes = CSV_PATH.read_bytes()
    bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        domain.add("D1.PARSE", False, f"UTF-8 decode failed: {exc}")
        return None

    csv.field_size_limit(10 * 1024 * 1024)
    parse_errors: list[str] = []
    try:
        reader_rows = list(csv.reader(io.StringIO(decoded, newline="")))
    except csv.Error as exc:
        parse_errors.append(f"csv.reader: {exc}")
        reader_rows = []
    try:
        with CSV_PATH.open("r", encoding="utf-8", newline="") as handle:
            dict_reader = csv.DictReader(handle)
            dict_header = list(dict_reader.fieldnames or [])
            dict_rows = list(dict_reader)
    except (csv.Error, UnicodeDecodeError) as exc:
        parse_errors.append(f"csv.DictReader: {exc}")
        dict_header = []
        dict_rows = []

    if parse_errors or not reader_rows:
        domain.add(
            "D1.PARSE",
            False,
            f"parse_errors={len(parse_errors)} bom={bom}",
            parse_errors or ["CSV contained no rows"],
        )
        return None

    header = reader_rows[0]
    data_rows_raw = reader_rows[1:]
    width_errors = []
    if len(header) != 39:
        width_errors.append(f"header has {len(header)} columns, expected 39")
    for index, row in enumerate(data_rows_raw, start=1):
        if len(row) != 39:
            width_errors.append(f"data row {index} has {len(row)} columns, expected 39")
            if len(width_errors) >= 12:
                break

    dict_mismatch = []
    if dict_header != header:
        dict_mismatch.append("csv.DictReader fieldnames differ from csv.reader header")
    if len(dict_rows) != len(data_rows_raw):
        dict_mismatch.append(
            f"DictReader row count {len(dict_rows)} != reader row count {len(data_rows_raw)}"
        )
    comparable = min(len(dict_rows), len(data_rows_raw))
    for index in range(comparable):
        raw = data_rows_raw[index]
        mapped = dict_rows[index]
        if len(raw) != len(header):
            continue
        for key, cell in zip(header, raw):
            if mapped.get(key) != cell:
                dict_mismatch.append(f"data row {index + 1} column {key!r} disagrees between readers")
                break
        if len(dict_mismatch) >= 8:
            break

    header_ok = header == CANONICAL_HEADERS
    parse_ok = not bom and not width_errors and not dict_mismatch and not parse_errors
    domain.add(
        "D1.PARSE",
        parse_ok,
        (
            f"utf-8 bytes={len(raw_bytes)} bom={str(bom).lower()} "
            f"data_rows={len(data_rows_raw)} width_errors={len(width_errors)} "
            f"reader_mismatches={len(dict_mismatch)} parse_errors={len(parse_errors)}"
        ),
        width_errors + dict_mismatch + parse_errors,
    )
    header_details = []
    if not header_ok:
        if len(header) == len(CANONICAL_HEADERS):
            for index, (got, expected) in enumerate(zip(header, CANONICAL_HEADERS), start=1):
                if got != expected:
                    header_details.append(f"column {index}: got {got!r}, expected {expected!r}")
        else:
            header_details.append(f"got {len(header)} names, expected 39")
    domain.add(
        "D1.HEADER",
        header_ok,
        f"canonical_header_match={str(header_ok).lower()} columns={len(header)}",
        header_details[:20],
    )
    if not parse_ok or not header_ok:
        return None

    records = []
    for raw in data_rows_raw:
        records.append({key: value for key, value in zip(header, raw)})
    return header, records


def group_products(records: list[dict]) -> tuple[list[dict], list[str]]:
    groups: list[dict] = []
    seen: dict[str, int] = {}
    errors: list[str] = []
    for index, row in enumerate(records, start=1):
        handle = row["Handle"]
        if groups and groups[-1]["handle"] == handle:
            groups[-1]["rows"].append((index, row))
            continue
        if handle in seen:
            errors.append(
                f"data row {index} repeats handle {handle!r} after another product "
                "(non-contiguous Shopify group)"
            )
        seen[handle] = index
        groups.append({"handle": handle, "rows": [(index, row)]})
    return groups, errors


def check_multirow(domain: Domain, groups: list[dict], contiguity_errors: list[str]) -> dict:
    product_leaks: list[str] = []
    image_only_leaks: list[str] = []
    variant_only_leaks: list[str] = []
    partial_images: list[str] = []
    blank_rows: list[str] = []
    primary_errors: list[str] = []
    image_only_rows = 0
    variant_only_rows = 0
    combined_rows = 0

    for group in groups:
        rows = group["rows"]
        primary_index, primary = rows[0]
        if primary["Status"] != "draft":
            primary_errors.append(
                f"data row {primary_index} {group['handle']} Status={primary['Status']!r}, expected 'draft'"
            )
        if primary["Published"] != "FALSE":
            primary_errors.append(
                f"data row {primary_index} {group['handle']} Published={primary['Published']!r}, expected 'FALSE'"
            )
        for field in PRIMARY_NONEMPTY_FIELDS:
            if primary[field].strip() == "":
                primary_errors.append(
                    f"data row {primary_index} {group['handle']} primary {field!r} is empty"
                )
        _classify_image(primary_index, primary, partial_images)
        for row_index, row in rows[1:]:
            for field in PRODUCT_LEVEL_FIELDS:
                if row[field] != "":
                    product_leaks.append(
                        f"data row {row_index} {group['handle']} continuation {field!r}={row[field]!r}"
                    )
                    if len(product_leaks) >= 20:
                        break
            kind = _classify_continuation(row_index, row, group["handle"], image_only_leaks, variant_only_leaks, partial_images, blank_rows)
            if kind == "image-only":
                image_only_rows += 1
            elif kind == "variant-only":
                variant_only_rows += 1
            elif kind == "combined":
                combined_rows += 1

    details = contiguity_errors + primary_errors + product_leaks + image_only_leaks + variant_only_leaks + partial_images + blank_rows
    ok = not details
    domain.add(
        "D1.MULTIROW",
        ok,
        (
            f"products={len(groups)} image_only_rows={image_only_rows} "
            f"variant_only_rows={variant_only_rows} combined_continuation_rows={combined_rows} "
            f"primary_errors={len(primary_errors)} product_field_leaks={len(product_leaks)} "
            f"image_only_variant_leaks={len(image_only_leaks)} "
            f"variant_only_image_leaks={len(variant_only_leaks)} "
            f"partial_image_rows={len(partial_images)} blank_continuation_rows={len(blank_rows)} "
            f"contiguity_errors={len(contiguity_errors)}"
        ),
        details[:40],
    )
    return {
        "image_only_rows": image_only_rows,
        "variant_only_rows": variant_only_rows,
        "combined_continuation_rows": combined_rows,
        "primary_errors": len(primary_errors),
        "product_field_leaks": len(product_leaks),
        "image_only_variant_leaks": len(image_only_leaks),
        "variant_only_image_leaks": len(variant_only_leaks),
        "partial_image_rows": len(partial_images),
        "blank_continuation_rows": len(blank_rows),
    }


def _classify_image(row_index: int, row: dict, partial_images: list[str]) -> None:
    present = filled_columns(row, IMAGE_COLUMNS)
    if present and set(present) != set(IMAGE_COLUMNS):
        missing = [column for column in IMAGE_COLUMNS if column not in present]
        partial_images.append(
            f"data row {row_index} partial image columns, missing {missing}"
        )


def _classify_continuation(
    row_index: int,
    row: dict,
    handle: str,
    image_only_leaks: list[str],
    variant_only_leaks: list[str],
    partial_images: list[str],
    blank_rows: list[str],
) -> str:
    image_present = filled_columns(row, IMAGE_COLUMNS)
    identity_present = filled_columns(row, VARIANT_IDENTITY)
    variant_present = filled_columns(row, VARIANT_COLUMNS)
    _classify_image(row_index, row, partial_images)
    if image_present and not identity_present:
        leaked = [column for column in VARIANT_COLUMNS if row[column] != ""]
        if leaked:
            image_only_leaks.append(
                f"data row {row_index} {handle} image-only row fills variant columns {leaked}"
            )
        return "image-only"
    if identity_present and not image_present:
        if variant_present and any(row[column] != "" for column in IMAGE_COLUMNS):
            variant_only_leaks.append(
                f"data row {row_index} {handle} variant-only row fills image columns"
            )
        return "variant-only"
    if identity_present and image_present:
        return "combined"
    if variant_present:
        image_only_leaks.append(
            f"data row {row_index} {handle} fills variant columns {variant_present} without variant identity or a complete image"
        )
        return "malformed"
    blank_rows.append(f"data row {row_index} {handle} continuation row has neither variant nor image data")
    return "blank"


def check_seo_price_sku(domain: Domain, groups: list[dict], plan_handles: list[str]) -> dict:
    csv_handles = [group["handle"] for group in groups]
    handle_errors: list[str] = []
    for handle in csv_handles:
        if not HANDLE_RE.fullmatch(handle or ""):
            handle_errors.append(f"product handle {handle!r} does not match {HANDLE_RE.pattern}")
    for group in groups:
        for row_index, row in group["rows"]:
            if row["Handle"] != group["handle"]:
                handle_errors.append(f"data row {row_index} Handle disagrees with its product group")
            elif not HANDLE_RE.fullmatch(row["Handle"]):
                handle_errors.append(f"data row {row_index} Handle {row['Handle']!r} is invalid")
    set_match = set(csv_handles) == set(plan_handles) and len(csv_handles) == 5 and len(plan_handles) == 5
    if len(csv_handles) != len(set(csv_handles)):
        handle_errors.append(f"duplicate product handles: {csv_handles}")
    if not set_match:
        handle_errors.append(
            f"CSV handles {csv_handles} do not match plan handles {plan_handles}"
        )
    domain.add(
        "D2.HANDLES",
        set_match and not handle_errors,
        (
            f"unique_products={len(set(csv_handles))} plan_products={len(plan_handles)} "
            f"set_match={str(set_match).lower()} invalid_handles={len(handle_errors)}"
        ),
        handle_errors[:20],
    )

    seo_errors: list[str] = []
    seo_stats: list[dict] = []
    for group in groups:
        primary = group["rows"][0][1]
        title = primary["SEO Title"]
        description = primary["SEO Description"]
        seo_stats.append(
            {
                "handle": group["handle"],
                "seo_title": title,
                "seo_title_len": len(title),
                "seo_description": description,
                "seo_description_len": len(description),
            }
        )
        if title.strip() == "":
            seo_errors.append(f"{group['handle']} SEO Title is empty")
        elif len(title) > 60:
            seo_errors.append(f"{group['handle']} SEO Title len={len(title)} > 60")
        if description.strip() == "":
            seo_errors.append(f"{group['handle']} SEO Description is empty")
        elif len(description) > 155:
            seo_errors.append(f"{group['handle']} SEO Description len={len(description)} > 155")
    title_max = max((item["seo_title_len"] for item in seo_stats), default=0)
    description_max = max((item["seo_description_len"] for item in seo_stats), default=0)
    domain.add(
        "D2.SEO",
        not seo_errors and len(seo_stats) == 5,
        (
            f"primary_seo_records={len(seo_stats)} seo_title_max={title_max}/60 "
            f"seo_description_max={description_max}/155 violations={len(seo_errors)}"
        ),
        seo_errors,
    )

    sku_seen: dict[str, str] = {}
    sku_errors: list[str] = []
    price_errors: list[str] = []
    prices: list[Decimal] = []
    variant_counts: dict[str, int] = {}
    for group in groups:
        count = 0
        for row_index, row in group["rows"]:
            sku = row["Variant SKU"]
            price_text = row["Variant Price"]
            compare_text = row["Variant Compare At Price"]
            is_variant = bool(filled_columns(row, VARIANT_IDENTITY))
            if not is_variant:
                if sku or price_text or compare_text:
                    sku_errors.append(
                        f"data row {row_index} {group['handle']} has variant pricing without variant identity"
                    )
                continue
            count += 1
            if sku == "":
                sku_errors.append(f"data row {row_index} {group['handle']} variant SKU is empty")
            elif sku in sku_seen:
                sku_errors.append(
                    f"duplicate Variant SKU {sku!r} on {group['handle']} and {sku_seen[sku]}"
                )
            else:
                sku_seen[sku] = group["handle"]
            price = parse_money(price_text)
            compare = parse_money(compare_text)
            if price is None:
                price_errors.append(
                    f"data row {row_index} {group['handle']} Variant Price {price_text!r} is not a number"
                )
            else:
                prices.append(price)
                if price < PRICE_MIN or price > PRICE_MAX:
                    price_errors.append(
                        f"data row {row_index} {group['handle']} Variant Price {price} outside [25.00, 80.00]"
                    )
            if compare is None:
                price_errors.append(
                    f"data row {row_index} {group['handle']} Variant Compare At Price {compare_text!r} is not a number"
                )
            elif price is not None and not compare > price:
                price_errors.append(
                    f"data row {row_index} {group['handle']} compare-at {compare} is not greater than price {price}"
                )
        variant_counts[group["handle"]] = count
        if count == 0:
            sku_errors.append(f"{group['handle']} has no variant rows")

    price_min = min(prices) if prices else None
    price_max = max(prices) if prices else None
    domain.add(
        "D2.SKU_PRICE",
        not sku_errors and not price_errors,
        (
            f"unique_skus={len(sku_seen)} sku_errors={len(sku_errors)} "
            f"price_errors={len(price_errors)} "
            f"price_min={price_min if price_min is not None else 'n/a'} "
            f"price_max={price_max if price_max is not None else 'n/a'} "
            f"compare_at_must_exceed_price=true"
        ),
        (sku_errors + price_errors)[:30],
    )
    return {
        "csv_order": csv_handles,
        "set_match": set_match,
        "seo": seo_stats,
        "seo_title_max": title_max,
        "seo_description_max": description_max,
        "unique_skus": len(sku_seen),
        "variant_counts": variant_counts,
        "price_min": None if price_min is None else f"{price_min:.2f}",
        "price_max": None if price_max is None else f"{price_max:.2f}",
        "sku_errors": len(sku_errors),
        "price_errors": len(price_errors),
    }


def check_compliance(domain: Domain, records: list[dict], handles: list[str]) -> dict:
    plan = load_json(PLAN_PATH)
    terms = union_terms(collect_plan_terms(plan))
    compiled = [(term, compile_term(term)) for term in terms]
    fixture_errors = []
    patterns = {term: pattern for term, pattern in compiled}
    for term, sample, expected in REGEX_FIXTURES:
        pattern = patterns.get(term) or compile_term(term)
        found = pattern.search(sample) is not None
        if found != expected:
            fixture_errors.append(
                f"fixture {term!r} on {sample!r}: expected {expected}, got {found}"
            )

    hits: list[dict] = []
    fields_scanned = 0

    def scan(location: str, text: str, handle: str) -> None:
        nonlocal fields_scanned
        if text == "":
            return
        fields_scanned += 1
        visible = html.unescape(text)
        for term, pattern in compiled:
            for match in pattern.finditer(visible):
                hits.append(
                    {
                        "term": term,
                        "handle": handle,
                        "location": location,
                        "excerpt": excerpt(visible, match.start(), match.end()),
                    }
                )

    for index, row in enumerate(records, start=1):
        for column in CANONICAL_HEADERS:
            scan(f"csv data row {index} {row['Handle']} :: {column}", row[column], row["Handle"])

    content_files = 0
    for handle in handles:
        path = CONTENT_DIR / f"{handle}.json"
        if not path.is_file():
            hits.append(
                {
                    "term": "(missing content file)",
                    "handle": handle,
                    "location": path.as_posix(),
                    "excerpt": "content JSON missing",
                }
            )
            continue
        content_files += 1
        payload = load_json(path)
        for json_path, text in iter_json_strings(payload, path.name):
            scan(f"02_content/{json_path}", text, handle)

    by_handle: dict[str, int] = {handle: 0 for handle in handles}
    for hit in hits:
        if hit["handle"] in by_handle and hit["term"] != "(missing content file)":
            by_handle[hit["handle"]] += 1
    ok = not hits and not fixture_errors
    details = fixture_errors + [
        f"{hit['location']}: term {hit['term']!r} excerpt {hit['excerpt']!r}" for hit in hits[:30]
    ]
    domain.add(
        "D3.PROHIBITED_TERMS",
        ok,
        (
            f"terms={len(terms)} plan_union_plus_standard=true "
            f"content_files={content_files} csv_rows={len(records)} "
            f"text_fields_scanned={fields_scanned} violations={len(hits)} "
            f"regex_fixture_errors={len(fixture_errors)}"
        ),
        details,
    )
    return {
        "terms": len(terms),
        "content_files": content_files,
        "text_fields_scanned": fields_scanned,
        "violations": len(hits),
        "fixture_errors": len(fixture_errors),
        "by_handle": by_handle,
        "hits": hits,
    }


def check_images(domain: Domain, groups: list[dict], plan_handles: list[str]) -> dict:
    prompts_doc = load_json(PROMPTS_PATH)
    manifest_doc = load_json(MANIFEST_PATH)
    prompt_products = {item["handle"]: item for item in prompts_doc.get("products", [])}
    manifest_index: dict[tuple[str, int], dict] = {}
    manifest_dupes: list[str] = []
    for item in manifest_doc:
        key = (item.get("handle"), item.get("position"))
        if key in manifest_index:
            manifest_dupes.append(f"duplicate manifest entry {key}")
        manifest_index[key] = item

    position_errors: list[str] = []
    file_errors: list[str] = []
    correspondence_errors: list[str] = []
    alt_mismatches: list[dict] = []
    png_ok = 0
    image_rows = 0
    product_image_stats: dict[str, dict] = {}
    prompt_size_mismatches = 0
    prompt_dimension_mismatches = 0
    manifest_size_mismatches = 0
    disk_pngs = sorted(IMAGES_DIR.rglob("*.png"))
    expected_disk: set[Path] = set()

    for handle in plan_handles:
        group = next((item for item in groups if item["handle"] == handle), None)
        content_path = CONTENT_DIR / f"{handle}.json"
        content = load_json(content_path) if content_path.is_file() else {}
        content_images = {int(item["position"]): item for item in content.get("images", [])} if content else {}
        prompt_images = {
            int(item["position"]): item
            for item in prompt_products.get(handle, {}).get("images", [])
        }
        csv_images: dict[int, dict] = {}
        if group is None:
            position_errors.append(f"{handle} missing from CSV")
        else:
            for row_index, row in group["rows"]:
                if row["Image Src"] == "" and row["Image Position"] == "" and row["Image Alt Text"] == "":
                    continue
                image_rows += 1
                position_text = row["Image Position"]
                if not re.fullmatch(r"[1-5]", position_text):
                    position_errors.append(
                        f"{handle} data row {row_index} Image Position {position_text!r} is outside 1..5"
                    )
                    continue
                position = int(position_text)
                if position in csv_images:
                    position_errors.append(f"{handle} duplicate Image Position {position}")
                alt = row["Image Alt Text"]
                if alt.strip() == "":
                    position_errors.append(f"{handle} position {position} Image Alt Text is empty")
                elif len(alt) > 125:
                    position_errors.append(
                        f"{handle} position {position} Image Alt Text len={len(alt)} > 125"
                    )
                csv_images[position] = {"row_index": row_index, "row": row, "alt": alt}

        positions = set(csv_images)
        if positions != {1, 2, 3, 4, 5}:
            position_errors.append(f"{handle} Image Position set is {sorted(positions)}, expected [1, 2, 3, 4, 5]")

        dims: list[str] = []
        verified = 0
        for position in range(1, 6):
            csv_item = csv_images.get(position)
            if csv_item is None:
                continue
            row = csv_item["row"]
            src_handle, filename = image_src_parts(row["Image Src"])
            if src_handle != handle or not filename:
                file_errors.append(
                    f"{handle} position {position} Image Src {row['Image Src']!r} does not end with {handle}/<filename>"
                )
                continue
            disk_path = IMAGES_DIR / handle / filename
            expected_disk.add(disk_path.resolve())
            if not disk_path.is_file():
                file_errors.append(f"missing file 03_images/{handle}/{filename}")
                continue
            width, height, png_error = read_png_ihdr(disk_path)
            size_bytes = disk_path.stat().st_size
            if png_error:
                file_errors.append(f"03_images/{handle}/{filename}: {png_error}")
            elif width is None or height is None or width < 512 or height < 512:
                file_errors.append(
                    f"03_images/{handle}/{filename}: dimensions {width}x{height} below 512"
                )
            elif size_bytes <= 50000:
                file_errors.append(
                    f"03_images/{handle}/{filename}: size {size_bytes} bytes is not greater than 50000"
                )
            else:
                verified += 1
                png_ok += 1
                dims.append(f"{width}x{height}")

            content_item = content_images.get(position)
            prompt_item = prompt_images.get(position)
            manifest_item = manifest_index.get((handle, position))
            relative = f"03_images/{handle}/{filename}"
            problems: list[str] = []
            if content_item is None:
                problems.append("content image missing")
            else:
                if content_item.get("filename") != filename:
                    problems.append(
                        f"content filename {content_item.get('filename')!r} != {filename!r}"
                    )
                if content_item.get("relative_path") != relative:
                    problems.append(
                        f"content relative_path {content_item.get('relative_path')!r} != {relative!r}"
                    )
                if content_item.get("alt_text") != csv_item["alt"]:
                    problems.append("content alt_text != CSV Image Alt Text")
                    alt_mismatches.append(
                        {
                            "handle": handle,
                            "position": position,
                            "filename": filename,
                            "csv_alt": csv_item["alt"],
                            "content_alt": content_item.get("alt_text"),
                            "manifest_alt": None if manifest_item is None else manifest_item.get("alt_text"),
                        }
                    )
            if prompt_item is None:
                problems.append("image_prompts entry missing")
            else:
                if prompt_item.get("filename") != filename:
                    problems.append(
                        f"prompt filename {prompt_item.get('filename')!r} != {filename!r}"
                    )
                if prompt_item.get("relative_path") != relative:
                    problems.append(
                        f"prompt relative_path {prompt_item.get('relative_path')!r} != {relative!r}"
                    )
                if width is not None and (
                    prompt_item.get("width") != width or prompt_item.get("height") != height
                ):
                    prompt_dimension_mismatches += 1
                if prompt_item.get("file_size_bytes") != size_bytes:
                    prompt_size_mismatches += 1
            if manifest_item is None:
                problems.append("manifest entry missing")
            else:
                if manifest_item.get("file") != relative:
                    problems.append(f"manifest file {manifest_item.get('file')!r} != {relative!r}")
                if manifest_item.get("alt_text") != csv_item["alt"]:
                    problems.append("manifest alt_text != CSV Image Alt Text")
                if manifest_item.get("image_src") != row["Image Src"]:
                    problems.append("manifest image_src != CSV Image Src")
                if manifest_item.get("file_size_bytes") != size_bytes:
                    manifest_size_mismatches += 1
                    problems.append(
                        f"manifest file_size_bytes {manifest_item.get('file_size_bytes')} != disk {size_bytes}"
                    )
            if problems:
                correspondence_errors.append(
                    f"{handle} position {position} {filename}: " + "; ".join(problems)
                )

        if set(content_images) != {1, 2, 3, 4, 5}:
            correspondence_errors.append(
                f"{handle} content image positions {sorted(content_images)} != [1, 2, 3, 4, 5]"
            )
        if set(prompt_images) != {1, 2, 3, 4, 5}:
            correspondence_errors.append(
                f"{handle} prompt image positions {sorted(prompt_images)} != [1, 2, 3, 4, 5]"
            )
        product_image_stats[handle] = {
            "images_verified": verified,
            "png_dimensions": dims[0] if dims and len(set(dims)) == 1 else ",".join(dims),
            "alt_mismatches": sum(1 for item in alt_mismatches if item["handle"] == handle),
            "positions_ok": positions == {1, 2, 3, 4, 5},
        }

    disk_resolved = {path.resolve() for path in disk_pngs}
    orphans = sorted(path.relative_to(ROOT).as_posix() for path in disk_resolved - expected_disk)
    missing = sorted(path.relative_to(ROOT).as_posix() for path in expected_disk - disk_resolved)
    orphan_ok = len(disk_pngs) == 25 and image_rows == 25 and not orphans and not missing
    domain.add(
        "D4.POSITIONS_ALT_LIMIT",
        not position_errors,
        (
            f"handles={len(plan_handles)} image_rows={image_rows} "
            f"position_or_alt_errors={len(position_errors)} alt_limit=125"
        ),
        position_errors[:30],
    )
    domain.add(
        "D4.PNG_FILES",
        not file_errors and png_ok == 25,
        (
            f"png_verified={png_ok}/25 signature=89 50 4E 47 0D 0A 1A 0A "
            f"min_dimensions=512x512 min_bytes_exclusive=50000 file_errors={len(file_errors)}"
        ),
        file_errors[:30],
    )
    domain.add(
        "D4.CORRESPONDENCE",
        not correspondence_errors and not manifest_dupes and len(manifest_doc) == 25,
        (
            f"manifest_entries={len(manifest_doc)} manifest_dupes={len(manifest_dupes)} "
            f"correspondence_errors={len(correspondence_errors)} "
            f"csv_vs_content_alt_mismatches={len(alt_mismatches)} "
            f"prompt_dimension_drift={prompt_dimension_mismatches} "
            f"prompt_filesize_drift={prompt_size_mismatches} "
            f"manifest_filesize_mismatches={manifest_size_mismatches}"
        ),
        (manifest_dupes + correspondence_errors)[:40],
    )
    domain.add(
        "D4.ORPHANS",
        orphan_ok,
        (
            f"disk_pngs={len(disk_pngs)} csv_image_rows={image_rows} "
            f"orphans={len(orphans)} missing={len(missing)}"
        ),
        orphans + missing,
    )
    return {
        "image_rows": image_rows,
        "png_ok": png_ok,
        "disk_pngs": len(disk_pngs),
        "orphans": orphans,
        "missing": missing,
        "alt_mismatches": alt_mismatches,
        "prompt_dimension_mismatches": prompt_dimension_mismatches,
        "prompt_size_mismatches": prompt_size_mismatches,
        "manifest_size_mismatches": manifest_size_mismatches,
        "products": product_image_stats,
        "correspondence_errors": len(correspondence_errors),
    }


def check_image_base_url(domain: Domain) -> dict:
    watched = [
        CSV_PATH,
        MANIFEST_PATH,
        BUILDER_PATH,
        PLAN_PATH,
        PROMPTS_PATH,
    ]
    watched.extend(sorted(CONTENT_DIR.glob("*.json")))
    before = snapshot_mtimes(watched)
    result = {
        "exit_code": None,
        "image_src_count": 0,
        "prefix_failures": 0,
        "double_slash_failures": 0,
        "stderr_tail": "",
        "upstream_mutated": False,
    }
    if not BUILDER_PATH.is_file():
        domain.add("D5.REWRITE", False, "build_shopify_csv.py is missing")
        return result
    with tempfile.TemporaryDirectory(prefix="shopify-qa-") as temporary:
        output_csv = Path(temporary) / "shopify_products_import.csv"
        output_manifest = Path(temporary) / "image_manifest.json"
        completed = subprocess.run(
            [
                sys.executable,
                str(BUILDER_PATH),
                "--image-base-url",
                IMAGE_BASE_URL,
                "--output",
                str(output_csv),
                "--manifest-output",
                str(output_manifest),
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        result["exit_code"] = completed.returncode
        result["stderr_tail"] = (completed.stderr or "")[-500:]
        prefix_failures: list[str] = []
        slash_failures: list[str] = []
        image_count = 0
        if completed.returncode == 0 and output_csv.is_file():
            with output_csv.open("r", encoding="utf-8", newline="") as handle:
                for index, row in enumerate(csv.DictReader(handle), start=1):
                    src = row.get("Image Src") or ""
                    if src == "":
                        continue
                    image_count += 1
                    product_handle = row.get("Handle") or ""
                    prefix = f"https://qa-test.example.com/media/{product_handle}/"
                    if not src.startswith(prefix):
                        prefix_failures.append(f"row {index} Image Src {src!r} does not start with {prefix}")
                    tail = src[len(prefix) :] if src.startswith(prefix) else ""
                    if src.startswith(prefix) and (tail == "" or "/" in tail):
                        prefix_failures.append(f"row {index} Image Src tail {tail!r} is not a single filename")
                    if has_malformed_double_slash(src):
                        slash_failures.append(f"row {index} malformed double slash in {src!r}")
        result["image_src_count"] = image_count
        result["prefix_failures"] = len(prefix_failures)
        result["double_slash_failures"] = len(slash_failures)
    after = snapshot_mtimes(watched)
    mutated = [path for path, stamp in before.items() if after.get(path) != stamp]
    result["upstream_mutated"] = bool(mutated)
    ok = (
        result["exit_code"] == 0
        and image_count == 25
        and not prefix_failures
        and not slash_failures
        and not mutated
    )
    details = prefix_failures[:15] + slash_failures[:10]
    if completed.returncode != 0:
        details.append(f"builder stderr: {result['stderr_tail']}")
    if mutated:
        details.append("upstream mtimes changed: " + ", ".join(mutated))
    domain.add(
        "D5.REWRITE",
        ok,
        (
            f"exit_code={result['exit_code']} image_src_count={image_count} "
            f"prefix=https://qa-test.example.com/media/<handle>/ "
            f"prefix_failures={len(prefix_failures)} "
            f"double_slash_failures={len(slash_failures)} "
            f"upstream_mutated={str(bool(mutated)).lower()}"
        ),
        details,
    )
    return result


def money_range(groups: list[dict], handle: str) -> str:
    prices: list[Decimal] = []
    group = next(item for item in groups if item["handle"] == handle)
    for _, row in group["rows"]:
        if not filled_columns(row, VARIANT_IDENTITY):
            continue
        price = parse_money(row["Variant Price"])
        if price is not None:
            prices.append(price)
    if not prices:
        return "n/a"
    return f"{min(prices):.2f}-{max(prices):.2f}"


def build_product_table(groups, plan_handles, seo_info, image_info, compliance_info) -> list[dict]:
    seo_by_handle = {item["handle"]: item for item in seo_info["seo"]}
    rows = []
    for handle in plan_handles:
        seo = seo_by_handle.get(handle, {})
        images = image_info["products"].get(handle, {})
        verified = images.get("images_verified", 0)
        alt_mismatches = images.get("alt_mismatches", 0)
        positions_ok = images.get("positions_ok", False)
        if positions_ok and alt_mismatches == 0 and verified == 5:
            alt_status = "PASS"
        elif not positions_ok:
            alt_status = "FAIL positions"
        else:
            alt_status = f"FAIL alt mismatch {alt_mismatches}/5"
        rows.append(
            {
                "handle": handle,
                "variants": seo_info["variant_counts"].get(handle, 0),
                "price_range": money_range(groups, handle),
                "seo_title_len": seo.get("seo_title_len"),
                "seo_description_len": seo.get("seo_description_len"),
                "images_verified": f"{verified}/5",
                "png_dimensions": images.get("png_dimensions", ""),
                "alt_position_status": alt_status,
                "compliance_violations": compliance_info["by_handle"].get(handle, 0),
            }
        )
    return rows


def print_domain(domain: Domain) -> None:
    print(f"-------- DOMAIN {domain.number}: {domain.title} --------")
    for check in domain.checks:
        status = "PASS" if check["pass"] else "FAIL"
        print(f"[{status}] {check['name']}  {check['summary']}")
        for line in check["details"]:
            print(f"    - {line}")
    print(f"DOMAIN {domain.number}: {'PASS' if domain.ok else 'FAIL'}")
    print()


def check_storefront_readiness(
    domain: Domain,
    groups: list[dict],
    check_live_urls: bool = False,
) -> dict[str, object]:
    tax_errors: list[str] = []
    vimg_errors: list[str] = []
    ux_errors: list[str] = []
    live_errors: list[str] = []
    variant_rows_checked = 0
    live_urls_checked = 0

    for group in groups:
        handle = group["handle"]
        rows = [row for _, row in group["rows"]]
        primary = rows[0]
        cat = (primary.get("Product Category") or "").strip()
        if cat not in OFFICIAL_PET_TAXONOMY:
            tax_errors.append(f"{handle}: unverified Product Category '{cat}'")

        body = primary.get("Body (HTML)") or ""
        if "<details" not in body.lower():
            ux_errors.append(f"{handle}: missing <details> collapsible sections for mobile UX")
        bullet_heads = re.findall(r"<li>\s*<strong>(.*?)</strong>", body, re.I | re.S)
        for bh in bullet_heads:
            plain = html.unescape(re.sub(r"<[^>]+>", "", bh)).strip()
            if len(plain) > 60:
                ux_errors.append(f"{handle}: possible keyword-stuffed bullet heading ({len(plain)} chars): {plain}")

        product_img_urls = {
            (r.get("Image Src") or "").strip()
            for r in rows
            if (r.get("Image Src") or "").strip()
        }
        for idx, r in enumerate(rows):
            if (r.get("Variant SKU") or "").strip():
                variant_rows_checked += 1
                vimg = (r.get("Variant Image") or "").strip()
                if not vimg:
                    vimg_errors.append(f"{handle} row {idx}: missing Variant Image")
                elif vimg not in product_img_urls:
                    vimg_errors.append(f"{handle} row {idx}: Variant Image not in product Image Src set")

        if check_live_urls:
            for u in sorted(product_img_urls):
                parsed = urllib.parse.urlparse(u)
                if parsed.scheme != "https" or (parsed.hostname or "").lower() in PLACEHOLDER_HOSTS:
                    live_errors.append(f"{handle}: non-live/placeholder Image Src {u}")
                    continue
                try:
                    req = urllib.request.Request(
                        u, headers={"Range": "bytes=0-15", "User-Agent": "Mozilla/5.0"}
                    )
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        sig = resp.read(8)
                        if resp.status not in (200, 206) or sig != b"\x89PNG\r\n\x1a\n":
                            live_errors.append(f"{handle}: bad HTTP/PNG response ({resp.status}) for {u}")
                        else:
                            live_urls_checked += 1
                except Exception as exc:
                    live_errors.append(f"{handle}: HTTP fetch failed for {u}: {exc}")

    domain.add(
        "D6.TAXONOMY",
        not tax_errors,
        f"verified_categories={len(groups) - len(tax_errors)}/{len(groups)} errors={len(tax_errors)}",
        tax_errors,
    )
    domain.add(
        "D6.VARIANT_IMAGE",
        not vimg_errors and variant_rows_checked > 0,
        f"variants_with_image={variant_rows_checked - len(vimg_errors)}/{variant_rows_checked} errors={len(vimg_errors)}",
        vimg_errors,
    )
    domain.add(
        "D6.MOBILE_DTC_UX",
        not ux_errors,
        f"products={len(groups)} collapsible_and_anti_stuffing_errors={len(ux_errors)}",
        ux_errors,
    )
    if check_live_urls:
        domain.add(
            "D6.LIVE_CDN_URLS",
            not live_errors and live_urls_checked > 0,
            f"live_png_ok={live_urls_checked} errors={len(live_errors)}",
            live_errors,
        )
    return {
        "taxonomy_errors": len(tax_errors),
        "variant_image_errors": len(vimg_errors),
        "ux_errors": len(ux_errors),
        "live_urls_checked": live_urls_checked,
        "live_url_errors": len(live_errors),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent QA verifier for Shopify export.")
    parser.add_argument(
        "--check-live-urls",
        action="store_true",
        help="Verify every Image Src is a live public HTTPS URL returning HTTP 200/206 PNG.",
    )
    cli_args = parser.parse_args()
    configure_stdio()
    if len(CANONICAL_HEADERS) != 39:
        print("internal error: canonical header list is not 39 columns")
        return 1
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    print("======== STAGE 4 QA ========")
    print(f"AUDIT_TIMESTAMP: {started}")
    print("COMMAND: python 04_export/verify_export.py")
    print(f"REPO: {ROOT}")
    print()

    plan = load_json(PLAN_PATH)
    plan_handles = [item["handle"] for item in plan["top5"]]
    observations: list[str] = []

    domain1 = Domain(1, "UTF-8 CSV parsing and Shopify header compliance")
    parsed = parse_csv(domain1)
    multirow_metrics: dict = {}
    groups: list[dict] = []
    if parsed is None:
        domain1.add("D1.MULTIROW", False, "skipped because CSV parse or header check failed")
    else:
        _, records = parsed
        groups, contiguity_errors = group_products(records)
        multirow_metrics = check_multirow(domain1, groups, contiguity_errors)
    print_domain(domain1)

    domain2 = Domain(2, "SEO limits, handle integrity, and pricing/SKU")
    if not groups:
        domain2.add("D2.HANDLES", False, "skipped because CSV grouping did not run")
        domain2.add("D2.SEO", False, "skipped")
        domain2.add("D2.SKU_PRICE", False, "skipped")
        seo_info = {
            "csv_order": [],
            "set_match": False,
            "seo": [],
            "seo_title_max": 0,
            "seo_description_max": 0,
            "unique_skus": 0,
            "variant_counts": {},
            "price_min": None,
            "price_max": None,
            "sku_errors": 0,
            "price_errors": 0,
        }
    else:
        seo_info = check_seo_price_sku(domain2, groups, plan_handles)
        if seo_info["csv_order"] != plan_handles and seo_info["set_match"]:
            observations.append(
                "CSV product order is "
                + ", ".join(seo_info["csv_order"])
                + ". Plan rank order is "
                + ", ".join(plan_handles)
                + ". The handle set matches. Row order is not a hard failure."
            )
    print_domain(domain2)

    domain3 = Domain(3, "Brand infringement and prohibited claims")
    if parsed is None:
        domain3.add("D3.PROHIBITED_TERMS", False, "skipped because CSV did not parse")
        compliance_info = {
            "terms": 0,
            "content_files": 0,
            "text_fields_scanned": 0,
            "violations": 0,
            "fixture_errors": 0,
            "by_handle": {},
            "hits": [],
        }
    else:
        compliance_info = check_compliance(domain3, records, plan_handles)
    print_domain(domain3)

    domain4 = Domain(4, "Image file to CSV position and alt-text verification")
    if not groups:
        domain4.add("D4.POSITIONS_ALT_LIMIT", False, "skipped")
        domain4.add("D4.PNG_FILES", False, "skipped")
        domain4.add("D4.CORRESPONDENCE", False, "skipped")
        domain4.add("D4.ORPHANS", False, "skipped")
        image_info = {
            "image_rows": 0,
            "png_ok": 0,
            "disk_pngs": 0,
            "orphans": [],
            "missing": [],
            "alt_mismatches": [],
            "prompt_dimension_mismatches": 0,
            "prompt_size_mismatches": 0,
            "manifest_size_mismatches": 0,
            "products": {},
            "correspondence_errors": 0,
        }
    else:
        image_info = check_images(domain4, groups, plan_handles)
        if image_info["prompt_size_mismatches"] or image_info["prompt_dimension_mismatches"]:
            observations.append(
                "image_prompts.json metadata drift against disk: "
                f"file_size mismatches={image_info['prompt_size_mismatches']}, "
                f"width/height mismatches={image_info['prompt_dimension_mismatches']}. "
                "Disk IHDR and byte size are the hard file checks. Manifest file_size_bytes is hard-checked against disk."
            )
    print_domain(domain4)

    domain5 = Domain(5, "--image-base-url rewrite smoke test")
    smoke_info = check_image_base_url(domain5)
    print_domain(domain5)

    domain6 = Domain(6, "Shopify storefront readiness, taxonomy, Variant Image, and DTC UX")
    if not groups:
        domain6.add("D6.TAXONOMY", False, "skipped")
        storefront_info = {}
    else:
        storefront_info = check_storefront_readiness(
            domain6, groups, check_live_urls=cli_args.check_live_urls
        )
    print_domain(domain6)

    domains = [domain1, domain2, domain3, domain4, domain5, domain6]
    verdict = "PASS" if all(domain.ok for domain in domains) else "FAIL"
    products = []
    if groups:
        products = build_product_table(groups, plan_handles, seo_info, image_info, compliance_info)

    print("======== SCORECARD ========")
    for domain in domains:
        evidence = "; ".join(check["summary"] for check in domain.checks)
        print(f"{domain.number} | {domain.title} | {'PASS' if domain.ok else 'FAIL'} | {evidence}")
    print()
    print("======== PRODUCT_TABLE ========")
    for product in products:
        print(
            f"{product['handle']} | variants={product['variants']} | "
            f"price={product['price_range']} | "
            f"seo_title={product['seo_title_len']}/60 | "
            f"seo_description={product['seo_description_len']}/155 | "
            f"images={product['images_verified']} | png={product['png_dimensions']} | "
            f"alt_position={product['alt_position_status']} | "
            f"compliance={product['compliance_violations']}"
        )
    print()
    print("======== OBSERVATIONS ========")
    if observations:
        for item in observations:
            print(f"- {item}")
    else:
        print("- none")
    print()
    print(f"VERDICT: {verdict}")
    print(f"EXIT_CODE: {0 if verdict == 'PASS' else 1}")

    summary = {
        "timestamp": started,
        "command": "python 04_export/verify_export.py",
        "verdict": verdict,
        "exit_code": 0 if verdict == "PASS" else 1,
        "domains": [
            {
                "number": domain.number,
                "title": domain.title,
                "pass": domain.ok,
                "checks": domain.checks,
            }
            for domain in domains
        ],
        "multirow": multirow_metrics,
        "seo_price": seo_info,
        "compliance": {
            "terms": compliance_info["terms"],
            "content_files": compliance_info["content_files"],
            "text_fields_scanned": compliance_info["text_fields_scanned"],
            "violations": compliance_info["violations"],
            "fixture_errors": compliance_info["fixture_errors"],
            "by_handle": compliance_info["by_handle"],
            "hits": compliance_info["hits"],
        },
        "images": image_info,
        "smoke": smoke_info,
        "products": products,
        "observations": observations,
        "plan_order": plan_handles,
    }
    print()
    print("======== JSON_SUMMARY ========")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("======== END_JSON_SUMMARY ========")
    return summary["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

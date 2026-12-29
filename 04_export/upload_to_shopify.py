#!/usr/bin/env python3
"""One-click Shopify uploader for MorrowPet products + 25 local HD PNG images.

Uses Python 3 standard library only (zero pip installs required).
Supports:
  1. Direct Shopify Admin GraphQL API upload (2025-10):
     - Auth via Dev Dashboard client_credentials (SHOPIFY_CLIENT_ID + SHOPIFY_CLIENT_SECRET)
       OR classic custom app token (SHOPIFY_ADMIN_TOKEN=shpat_...).
     - Uploads all 25 local PNG images via stagedUploadsCreate -> GCS POST/PUT.
     - Atomically creates/updates all 5 products via productSet (idempotent by handle)
       with exact official Shopify Taxonomy Category GIDs, SEO metadata, HTML body,
       all 25 variants (SKU, Price, Compare At Price, Weight), and 5 images + Alt Text each.
  2. CSV rebuild mode (--mode csv --sample-file-url <url>):
     - Auto-extracts your Shopify Content -> Files CDN prefix and rebuilds
       04_export/shopify_products_import.csv with real live Shopify CDN URLs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "02_content"
IMAGES_DIR = ROOT / "03_images"
PLAN_FILE = ROOT / "01_research" / "top5_seo_plan.json"
ENV_FILE = ROOT / ".env.local"
RESULT_FILE = ROOT / "04_export" / "upload_result.json"
API_VERSION = "2025-10"

# Verified verbatim against https://raw.githubusercontent.com/Shopify/product-taxonomy/main/dist/en/categories.txt
OFFICIAL_TAXONOMY_GIDS = {
    "Animals & Pet Supplies > Pet Supplies > Cat Supplies > Cat Litter > Cat Litter Boxes": (
        "gid://shopify/TaxonomyCategory/ap-2-2-4-3"
    ),
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Water Fountains": (
        "gid://shopify/TaxonomyCategory/ap-2-14-8"
    ),
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Automatic Feeders": (
        "gid://shopify/TaxonomyCategory/ap-2-14-1"
    ),
    "Animals & Pet Supplies > Pet Supplies > Pet Collars & Harnesses > Harnesses": (
        "gid://shopify/TaxonomyCategory/ap-2-17-4"
    ),
    "Animals & Pet Supplies > Pet Supplies > Pet Bowls, Feeders & Waterers > Slow Feeder Bowls": (
        "gid://shopify/TaxonomyCategory/ap-2-14-5"
    ),
}

STAGED_UPLOADS_MUTATION = """
mutation stagedUploadsCreate($input: [StagedUploadInput!]!) {
  stagedUploadsCreate(input: $input) {
    stagedTargets {
      url
      resourceUrl
      parameters {
        name
        value
      }
    }
    userErrors {
      field
      message
    }
  }
}
"""

PRODUCT_SET_MUTATION = """
mutation productSet($input: ProductSetInput!, $identifier: ProductSetIdentifiers, $synchronous: Boolean!) {
  productSet(input: $input, identifier: $identifier, synchronous: $synchronous) {
    product {
      id
      handle
      title
      status
      category {
        id
        fullName
      }
      seo {
        title
        description
      }
      variantsCount {
        count
      }
      mediaCount {
        count
      }
    }
    userErrors {
      field
      message
      code
    }
  }
}
"""

PRIMARY_LOCATION_QUERY = """
query primaryLocation {
  locations(first: 1, includeLegacy: false) {
    nodes {
      id
      name
    }
  }
}
"""


def load_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            env[key] = val
    return env


def save_env_file(path: Path, values: dict[str, str]) -> None:
    lines = [
        "# Local Shopify credentials (gitignored - never commit)",
        f"SHOPIFY_STORE_DOMAIN={values.get('SHOPIFY_STORE_DOMAIN', '')}",
        f"SHOPIFY_ADMIN_TOKEN={values.get('SHOPIFY_ADMIN_TOKEN', '')}",
        f"SHOPIFY_CLIENT_ID={values.get('SHOPIFY_CLIENT_ID', '')}",
        f"SHOPIFY_CLIENT_SECRET={values.get('SHOPIFY_CLIENT_SECRET', '')}",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def normalize_domain(raw: str) -> str:
    domain = raw.strip()
    domain = re.sub(r"^https?://", "", domain, flags=re.IGNORECASE)
    domain = domain.split("/")[0].strip()
    if domain and "." not in domain:
        domain = f"{domain}.myshopify.com"
    return domain


def load_products() -> list[dict[str, Any]]:
    files = {
        json.loads(p.read_text(encoding="utf-8"))["handle"]: p
        for p in CONTENT_DIR.glob("*.json")
    }
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    order = [
        item["handle"]
        for item in (plan.get("top5") or plan.get("products") or [])
        if item.get("handle") in files
    ]
    order += sorted(set(files) - set(order))

    products: list[dict[str, Any]] = []
    for handle in order:
        data = json.loads(files[handle].read_text(encoding="utf-8"))
        cat_name = data["product_category"]
        if cat_name not in OFFICIAL_TAXONOMY_GIDS:
            raise ValueError(
                f"Product {handle} has unmapped product_category: {cat_name}"
            )
        images = sorted(data.get("images", []), key=lambda x: x["position"])
        if len(images) != 5:
            raise ValueError(f"Product {handle} expected 5 images, found {len(images)}")
        for img in images:
            img_path = IMAGES_DIR / handle / img["filename"]
            if not img_path.is_file():
                raise FileNotFoundError(f"Missing image file: {img_path}")
            if img_path.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"Invalid PNG header: {img_path}")
            img["_local_path"] = img_path
        data["_category_gid"] = OFFICIAL_TAXONOMY_GIDS[cat_name]
        data["_sorted_images"] = images
        products.append(data)
    return products


def exchange_client_credentials(
    domain: str, client_id: str, client_secret: str
) -> str:
    url = f"https://{domain}/admin/oauth/access_token"
    payload = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"OAuth client_credentials exchange failed ({e.code}): {detail}"
        ) from e
    token = body.get("access_token")
    if not token:
        raise RuntimeError(f"No access_token returned from {url}: {body}")
    return token


def shopify_graphql(
    domain: str, token: str, query: str, variables: dict[str, Any] | None = None
) -> dict[str, Any]:
    url = f"https://{domain}/admin/api/{API_VERSION}/graphql.json"
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Shopify GraphQL HTTP {e.code}: {detail}") from e
    if data.get("errors"):
        raise RuntimeError(f"Shopify GraphQL errors: {json.dumps(data['errors'], ensure_ascii=False)}")
    return data["data"]


def upload_binary_to_staged_target(target: dict[str, Any], file_path: Path) -> str:
    url = target["url"]
    params = target.get("parameters") or []
    file_bytes = file_path.read_bytes()

    if params:
        boundary = f"----MorrowPetShopifyUpload{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for param in params:
            name = param["name"]
            value = param["value"]
            chunks.append(f"--{boundary}\r\n".encode("utf-8"))
            chunks.append(
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
            )
            chunks.append(f"{value}\r\n".encode("utf-8"))
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="file"; filename="{file_path.name}"\r\n'
                "Content-Type: image/png\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(file_bytes)
        chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(chunks)
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
            },
            method="POST",
        )
    else:
        req = urllib.request.Request(
            url,
            data=file_bytes,
            headers={
                "Content-Type": "image/png",
                "Content-Length": str(len(file_bytes)),
            },
            method="PUT",
        )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"Unexpected staged upload status {resp.status}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Staged binary upload failed for {file_path.name} ({e.code}): {detail}"
        ) from e
    return target["resourceUrl"]


def build_product_set_input(
    product: dict[str, Any],
    staged_files: list[dict[str, str]],
    status: str,
    location_id: str | None,
) -> dict[str, Any]:
    options_meta = product.get("options", [])
    variants = product.get("variants", [])

    # Preserve ordered unique option values for each option position
    option_names = [opt["name"] for opt in options_meta]
    product_options = []
    for idx, opt_name in enumerate(option_names, start=1):
        val_key = f"option{idx}_value"
        seen_vals: list[str] = []
        for v in variants:
            val = (v.get(val_key) or "").strip()
            if val and val not in seen_vals:
                seen_vals.append(val)
        product_options.append(
            {
                "name": opt_name,
                "position": idx,
                "values": [{"name": val} for val in seen_vals],
            }
        )

    variant_inputs = []
    for v in variants:
        opt_values = []
        for idx, opt_name in enumerate(option_names, start=1):
            val = (v.get(f"option{idx}_value") or "").strip()
            if val:
                opt_values.append({"optionName": opt_name, "name": val})

        inv_item: dict[str, Any] = {
            "tracked": True,
            "requiresShipping": bool(v.get("requires_shipping", True)),
        }
        grams = v.get("grams")
        if grams is not None and str(grams).strip() != "":
            inv_item["measurement"] = {
                "weight": {"value": float(grams), "unit": "GRAMS"}
            }

        v_input: dict[str, Any] = {
            "optionValues": opt_values,
            "sku": v["sku"],
            "price": f"{float(v['price']):.2f}",
            "compareAtPrice": f"{float(v['compare_at_price']):.2f}",
            "inventoryPolicy": str(v.get("inventory_policy", "deny")).upper(),
            "taxable": bool(v.get("taxable", True)),
            "inventoryItem": inv_item,
        }
        if location_id and v.get("inventory_qty") is not None:
            v_input["inventoryQuantities"] = [
                {
                    "locationId": location_id,
                    "name": "available",
                    "quantity": int(v["inventory_qty"]),
                }
            ]
        variant_inputs.append(v_input)

    return {
        "title": product["title"],
        "handle": product["handle"],
        "descriptionHtml": product["body_html"],
        "vendor": product["vendor"],
        "productType": product["type"],
        "category": product["_category_gid"],
        "tags": product.get("tags", []),
        "status": status.upper(),
        "seo": {
            "title": product["seo_title"],
            "description": product["seo_description"],
        },
        "productOptions": product_options,
        "files": staged_files,
        "variants": variant_inputs,
    }


def resolve_credentials(interactive: bool) -> tuple[str, str]:
    file_env = load_env_file(ENV_FILE)
    merged = {**file_env, **os.environ}
    domain = normalize_domain(merged.get("SHOPIFY_STORE_DOMAIN", ""))
    token = merged.get("SHOPIFY_ADMIN_TOKEN", "").strip()
    client_id = merged.get("SHOPIFY_CLIENT_ID", "").strip()
    client_secret = merged.get("SHOPIFY_CLIENT_SECRET", "").strip()

    if interactive and (not domain or (not token and not (client_id and client_secret))):
        print("\n=== 首次配置 Shopify 店铺凭证（仅保存在本地 .env.local，绝不提交 git）===")
        if not domain:
            domain = normalize_domain(
                input("请输入店铺域名（例如 my-store.myshopify.com）: ")
            )
        if not token and not (client_id and client_secret):
            print("请选择鉴权方式：")
            print("  1) Admin API Token (shpat_...)")
            print("  2) Dev Dashboard Client ID + Client Secret (2026 新版应用)")
            choice = input("输入 1 或 2 [默认 1]: ").strip() or "1"
            if choice == "2":
                client_id = input("请输入 SHOPIFY_CLIENT_ID: ").strip()
                client_secret = input("请输入 SHOPIFY_CLIENT_SECRET (shpss_...): ").strip()
            else:
                token = input("请输入 SHOPIFY_ADMIN_TOKEN (shpat_...): ").strip()
        save_env_file(
            ENV_FILE,
            {
                "SHOPIFY_STORE_DOMAIN": domain,
                "SHOPIFY_ADMIN_TOKEN": token,
                "SHOPIFY_CLIENT_ID": client_id,
                "SHOPIFY_CLIENT_SECRET": client_secret,
            },
        )
        print(f"已保存本地配置到 {ENV_FILE}\n")

    if not domain:
        raise RuntimeError(
            "缺少 SHOPIFY_STORE_DOMAIN。请在 .env.local 配置店铺域名（例如 xxx.myshopify.com）。"
        )
    if not token:
        if client_id and client_secret:
            print(f"[Auth] 正在通过 client_credentials 向 {domain} 申请临时 Admin API Token...")
            token = exchange_client_credentials(domain, client_id, client_secret)
            print("[Auth] 获取 Token 成功。")
        else:
            raise RuntimeError(
                "缺少鉴权凭证：请在 .env.local 配置 SHOPIFY_ADMIN_TOKEN，或同时配置 SHOPIFY_CLIENT_ID 与 SHOPIFY_CLIENT_SECRET。"
            )
    return domain, token


def run_csv_mode(sample_url: str) -> int:
    url = sample_url.strip()
    if not url:
        url = input(
            "请粘贴任意一张已上传到 Shopify「内容 -> 文件」的图片完整链接（或 CDN 前缀）: "
        ).strip()
    if not url.startswith("http"):
        print("错误：请输入有效的 https:// 链接。", file=sys.stderr)
        return 1
    clean = url.split("?", 1)[0].rstrip("/")
    if clean.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        base_url = clean.rsplit("/", 1)[0]
    else:
        base_url = clean
    print(f"[CSV] 提取到 Shopify Files CDN 前缀: {base_url}")
    cmd = [
        sys.executable,
        str(ROOT / "04_export" / "build_shopify_csv.py"),
        "--flat-image-names",
        "--image-base-url",
        base_url,
        "--export-upload-dir",
        str(ROOT / "04_export" / "shopify_files_upload"),
    ]
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        return res.returncode
    print(f"[CSV] 已生成可直接导入的带图 CSV: {ROOT / '04_export' / 'shopify_products_import.csv'}")
    print("[CSV] 提示：在 Shopify Admin -> Products -> Import 上传该 CSV，如已有旧草稿请勾选 Overwrite products with matching handles。")
    return 0


def run_api_upload(status: str, dry_run: bool, interactive: bool) -> int:
    products = load_products()
    total_variants = sum(len(p["variants"]) for p in products)
    total_images = sum(len(p["_sorted_images"]) for p in products)
    print(
        f"[Check] 本地校验通过：{len(products)} 个商品 / {total_variants} 个变体 / {total_images} 张高清 PNG / 全部官方 Shopify 类目 GID 已匹配。"
    )
    for idx, p in enumerate(products, start=1):
        print(
            f"  {idx}. {p['handle']} | 变体={len(p['variants'])} | 图片={len(p['_sorted_images'])} | 类目={p['_category_gid']}"
        )

    if dry_run:
        sample_payload = build_product_set_input(
            products[0],
            [
                {
                    "originalSource": f"staged://{img['filename']}",
                    "alt": img["alt_text"],
                    "contentType": "IMAGE",
                }
                for img in products[0]["_sorted_images"]
            ],
            status=status,
            location_id=None,
        )
        print(
            f"\n[Dry-Run] GraphQL productSet 载荷构建校验通过（首品 {sample_payload['handle']}，"
            f"category={sample_payload['category']}，options={len(sample_payload['productOptions'])}，"
            f"variants={len(sample_payload['variants'])}，files={len(sample_payload['files'])}）。"
        )
        print("[Dry-Run] 未发送任何网络请求。去掉 --dry-run 即可一键直传到 Shopify 后台。")
        return 0

    domain, token = resolve_credentials(interactive=interactive)

    # Try fetching primary location ID for inventory quantities (optional scope read_locations)
    location_id: str | None = None
    try:
        loc_data = shopify_graphql(domain, token, PRIMARY_LOCATION_QUERY)
        nodes = loc_data.get("locations", {}).get("nodes") or []
        if nodes:
            location_id = nodes[0]["id"]
            print(f"[Location] 已获取默认仓库: {nodes[0]['name']} ({location_id})")
    except Exception as exc:
        print(f"[Location] 跳过库存数量写入（无 read_locations 权限或仓库查询受限: {exc}）")

    results: list[dict[str, Any]] = []
    for idx, p in enumerate(products, start=1):
        handle = p["handle"]
        images = p["_sorted_images"]
        print(f"\n[{idx}/{len(products)}] 正在上传 {handle} ...")

        stage_inputs = [
            {
                "filename": f"{handle}__{img['filename']}",
                "mimeType": "image/png",
                "resource": "PRODUCT_IMAGE",
                "httpMethod": "POST",
                "fileSize": str(img["_local_path"].stat().st_size),
            }
            for img in images
        ]
        stage_resp = shopify_graphql(
            domain, token, STAGED_UPLOADS_MUTATION, {"input": stage_inputs}
        )["stagedUploadsCreate"]
        if stage_resp.get("userErrors"):
            raise RuntimeError(
                f"stagedUploadsCreate failed for {handle}: {stage_resp['userErrors']}"
            )
        targets = stage_resp["stagedTargets"]
        if len(targets) != len(images):
            raise RuntimeError(
                f"Expected {len(images)} staged targets for {handle}, got {len(targets)}"
            )

        staged_files: list[dict[str, str]] = []
        for img, target in zip(images, targets):
            print(f"    -> 上传图片 {img['position']}/5: {img['filename']}")
            resource_url = upload_binary_to_staged_target(target, img["_local_path"])
            staged_files.append(
                {
                    "originalSource": resource_url,
                    "alt": img["alt_text"],
                    "contentType": "IMAGE",
                }
            )

        product_input = build_product_set_input(
            p, staged_files=staged_files, status=status, location_id=location_id
        )
        set_resp = shopify_graphql(
            domain,
            token,
            PRODUCT_SET_MUTATION,
            {
                "input": product_input,
                "identifier": {"handle": handle},
                "synchronous": True,
            },
        )["productSet"]
        if set_resp.get("userErrors"):
            raise RuntimeError(
                f"productSet failed for {handle}: {set_resp['userErrors']}"
            )
        created = set_resp["product"]
        numeric_id = created["id"].rsplit("/", 1)[-1]
        store_slug = domain.replace(".myshopify.com", "")
        admin_url = f"https://admin.shopify.com/store/{store_slug}/products/{numeric_id}"
        print(
            f"    [OK] {created['title']} | Status={created['status']} | "
            f"Category={(created.get('category') or {}).get('fullName')} | "
            f"Variants={created['variantsCount']['count']} | Media={created['mediaCount']['count']}"
        )
        print(f"    [Admin] {admin_url}")
        results.append(
            {
                "handle": handle,
                "product_id": created["id"],
                "admin_url": admin_url,
                "status": created["status"],
                "category": created.get("category"),
                "variants_count": created["variantsCount"]["count"],
                "media_count": created["mediaCount"]["count"],
            }
        )

    summary = {
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "store_domain": domain,
        "api_version": API_VERSION,
        "total_products": len(results),
        "products": results,
    }
    RESULT_FILE.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n=== 全部完成！已成功上传 {len(results)} 个商品及 25 张高清图 ===")
    print(f"详细结果已保存至: {RESULT_FILE}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="One-click Shopify product + HD image uploader."
    )
    parser.add_argument(
        "--mode",
        choices=["api", "csv"],
        default="api",
        help="api: direct Shopify Admin GraphQL upload (default); csv: rebuild CSV with Shopify Files URL.",
    )
    parser.add_argument(
        "--status",
        choices=["DRAFT", "ACTIVE"],
        default="DRAFT",
        help="Shopify product status for API upload (default: DRAFT).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate all 5 products, 25 variants, 25 PNGs, and GraphQL payloads without uploading.",
    )
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Fail instead of prompting interactively if credentials are missing.",
    )
    parser.add_argument(
        "--sample-file-url",
        default="",
        help="Used with --mode csv: any uploaded Shopify Files image URL or CDN prefix.",
    )
    args = parser.parse_args()

    try:
        if args.mode == "csv":
            return run_csv_mode(args.sample_file_url)
        return run_api_upload(
            status=args.status, dry_run=args.dry_run, interactive=not args.no_prompt
        )
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

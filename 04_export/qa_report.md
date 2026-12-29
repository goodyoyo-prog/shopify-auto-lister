# Stage 4 Independent QA Audit Report / 第四阶段独立质量审计报告

Read-only audit of the Stage 3 Shopify export. Upstream files under `01_research/`, `02_content/`, `03_images/`, and the existing `04_export/build_shopify_csv.py`, `shopify_products_import.csv`, and `image_manifest.json` were not modified. This report records the run of the standalone verifier.

本报告是对第三阶段 Shopify 导出的只读审计。`01_research/`、`02_content/`、`03_images/` 以及已有的 `04_export/build_shopify_csv.py`、`shopify_products_import.csv`、`image_manifest.json` 均未改动。下列数字来自独立验证脚本的同一次运行。

## 1. Overall QA Verdict / 总判定

**FAIL / 不通过**

| Field / 项目 | Value / 结果 |
| --- | --- |
| Verdict / 判定 | FAIL |
| Audit timestamp / 审计时间 | 2026-12-29T12:58:23+08:00 |
| Verification command / 验证命令 | `python 04_export/verify_export.py` |
| Exit code / 退出码 | 1 |
| Checker / 检查器 | `04_export/verify_export.py` (Python 3, standard library only / 仅标准库) |

Four of the five hard domains passed: UTF-8 CSV structure, SEO/handle/price/SKU rules, prohibited-term scan, and the `--image-base-url` rewrite. Domain 4 fails. All 25 CSV `Image Alt Text` values match `04_export/image_manifest.json` and all 25 disagree with `02_content/<handle>.json` `images[].alt_text`. Image position, filename, relative path, and the PNG bytes still line up across the CSV, content JSON, `03_images/image_prompts.json`, the manifest, and disk.

五项硬指标中有四项通过：UTF-8 CSV 结构、SEO/Handle/价格/SKU、禁用词扫描，以及 `--image-base-url` 重写。第 4 域不通过。25 条 CSV `Image Alt Text` 都与 `04_export/image_manifest.json` 一致，但 25 条都与 `02_content/<handle>.json` 的 `images[].alt_text` 不一致。图片位置、文件名、相对路径和 PNG 文件本身在 CSV、内容 JSON、`03_images/image_prompts.json`、清单和磁盘之间仍然一一对应。

Blocking defect / 阻断缺陷: `04_export/build_shopify_csv.py` sets each exported alt to `{Title} - image {position}` and writes that same string into the CSV and the manifest. It does not copy the descriptive `alt_text` already stored on the content image. This audit records that mismatch and does not patch the builder.

## 2. Hard-Metric Scorecard / 硬指标记分卡

| # | Domain / 审计域 | Status / 状态 | Numeric evidence / 数值证据 |
| --- | --- | --- | --- |
| 1 | UTF-8 CSV parsing and official 39-column Shopify header / UTF-8 CSV 解析与 39 列官方表头 | PASS | UTF-8 bytes=41127, BOM=false, parse_errors=0, reader mismatches=0, data_rows=32, columns=39 exact match. Primary errors=0. Continuation product-field leaks=0. image-only rows=7, variant-only rows=7, combined continuation rows=13, partial image rows=0, blank continuation rows=0. |
| 2 | SEO limits, handle integrity, pricing and SKU / SEO 上限、Handle、价格与 SKU | PASS | Unique products=5, plan products=5, handle set match=true, invalid handles=0. SEO Title max=55/60, SEO Description max=152/155, violations=0. Unique Variant SKUs=25, sku_errors=0, price_errors=0, price min=32.99, price max=76.99, every compare-at price is greater than its variant price. |
| 3 | Brand infringement and prohibited claims / 品牌侵权与禁止性宣称 | PASS | Union of every `forbidden_terms_to_avoid` plus the standard trademark and claim list = 79 terms. Content files=5, CSV rows=32, non-empty text fields scanned=992, violations=0, regex fixture errors=0. |
| 4 | Image file ↔ CSV position / alt text / 图片文件与 CSV 位置、alt 一一对应 | FAIL | Image rows=25. Position set {1,2,3,4,5} on every handle, alt length errors=0 (limit 125). PNG verified=25/25 (magic `89 50 4E 47 0D 0A 1A 0A`, IHDR ≥512×512, size > 50000). Disk PNGs=25, orphans=0, missing=0. Manifest entries=25, manifest dupes=0, manifest file-size mismatches=0, prompt dimension drift=0, prompt file-size drift=0. CSV vs content alt mismatches=25. Correspondence errors=25, all of them this alt mismatch. |
| 5 | `--image-base-url` rewrite smoke test / 图片基址重写冒烟测试 | PASS | Builder exit_code=0. Non-empty Image Src count=25. Prefix failures=0. Double-slash failures=0. Upstream file mtimes mutated=false. |

Scorecard lines printed by the verifier / 脚本打印的记分卡原文:

```text
1 | UTF-8 CSV parsing and Shopify header compliance | PASS | utf-8 bytes=41127 bom=false data_rows=32 width_errors=0 reader_mismatches=0 parse_errors=0; canonical_header_match=true columns=39; products=5 image_only_rows=7 variant_only_rows=7 combined_continuation_rows=13 primary_errors=0 product_field_leaks=0 image_only_variant_leaks=0 variant_only_image_leaks=0 partial_image_rows=0 blank_continuation_rows=0 contiguity_errors=0
2 | SEO limits, handle integrity, and pricing/SKU | PASS | unique_products=5 plan_products=5 set_match=true invalid_handles=0; primary_seo_records=5 seo_title_max=55/60 seo_description_max=152/155 violations=0; unique_skus=25 sku_errors=0 price_errors=0 price_min=32.99 price_max=76.99 compare_at_must_exceed_price=true
3 | Brand infringement and prohibited claims | PASS | terms=79 plan_union_plus_standard=true content_files=5 csv_rows=32 text_fields_scanned=992 violations=0 regex_fixture_errors=0
4 | Image file to CSV position and alt-text verification | FAIL | handles=5 image_rows=25 position_or_alt_errors=0 alt_limit=125; png_verified=25/25 signature=89 50 4E 47 0D 0A 1A 0A min_dimensions=512x512 min_bytes_exclusive=50000 file_errors=0; manifest_entries=25 manifest_dupes=0 correspondence_errors=25 csv_vs_content_alt_mismatches=25 prompt_dimension_drift=0 prompt_filesize_drift=0 manifest_filesize_mismatches=0; disk_pngs=25 csv_image_rows=25 orphans=0 missing=0
5 | --image-base-url rewrite smoke test | PASS | exit_code=0 image_src_count=25 prefix=https://qa-test.example.com/media/<handle>/ prefix_failures=0 double_slash_failures=0 upstream_mutated=false
VERDICT: FAIL
EXIT_CODE: 1
```

## 3. Per-Product Audit Table / 分产品审计表

Rows follow `01_research/top5_seo_plan.json` rank order. Price range is Variant Price only. SEO lengths use Python `len()` on the primary-row cell. PNG dimensions are IHDR width×height in position order 1 through 5. Compliance counts are prohibited-term hits in that product's CSV rows and content JSON.

行序按 `01_research/top5_seo_plan.json` 的排名。价格区间只统计 Variant Price。SEO 长度是主行单元格的 Python `len()`。PNG 尺寸是 IHDR 宽×高，按位置 1 到 5。合规违规数是该产品 CSV 行与内容 JSON 中的禁用词命中数。

| Handle | Variants / 变体数 | Price range USD / 价格区间 | SEO Title /60 | SEO Description /155 | Images verified / 图片 | PNG dimensions / 尺寸 | Alt text and position / Alt 与位置 | Compliance violations / 合规违规 |
| --- | ---: | --- | ---: | ---: | --- | --- | --- | ---: |
| stainless-steel-high-side-cat-litter-box | 3 | 44.99–62.99 | 53/60 | 146/155 | 5/5 | 1024×1024 (all 5) | FAIL, alt mismatch 5/5; positions {1,2,3,4,5} | 0 |
| quiet-stainless-cat-water-fountain | 3 | 54.99–72.99 | 52/60 | 147/155 | 5/5 | 1024×1024 (all 5) | FAIL, alt mismatch 5/5; positions {1,2,3,4,5} | 0 |
| offline-timer-automatic-cat-feeder | 4 | 64.99–76.99 | 55/60 | 144/155 | 5/5 | pos 1–2: 1024×1024; pos 3–5: 1254×1254 | FAIL, alt mismatch 5/5; positions {1,2,3,4,5} | 0 |
| chafe-free-front-clip-dog-harness | 12 | 36.99–52.99 | 49/60 | 152/155 | 5/5 | 1254×1254 (all 5) | FAIL, alt mismatch 5/5; positions {1,2,3,4,5} | 0 |
| stainless-steel-slow-feeder-bowl-set | 3 | 32.99–42.99 | 52/60 | 144/155 | 5/5 | 1254×1254 (all 5) | FAIL, alt mismatch 5/5; positions {1,2,3,4,5} | 0 |

Verifier product lines / 脚本产品行原文:

```text
stainless-steel-high-side-cat-litter-box | variants=3 | price=44.99-62.99 | seo_title=53/60 | seo_description=146/155 | images=5/5 | png=1024x1024 | alt_position=FAIL alt mismatch 5/5 | compliance=0
quiet-stainless-cat-water-fountain | variants=3 | price=54.99-72.99 | seo_title=52/60 | seo_description=147/155 | images=5/5 | png=1024x1024 | alt_position=FAIL alt mismatch 5/5 | compliance=0
offline-timer-automatic-cat-feeder | variants=4 | price=64.99-76.99 | seo_title=55/60 | seo_description=144/155 | images=5/5 | png=1024x1024,1024x1024,1254x1254,1254x1254,1254x1254 | alt_position=FAIL alt mismatch 5/5 | compliance=0
chafe-free-front-clip-dog-harness | variants=12 | price=36.99-52.99 | seo_title=49/60 | seo_description=152/155 | images=5/5 | png=1254x1254 | alt_position=FAIL alt mismatch 5/5 | compliance=0
stainless-steel-slow-feeder-bowl-set | variants=3 | price=32.99-42.99 | seo_title=52/60 | seo_description=144/155 | images=5/5 | png=1254x1254 | alt_position=FAIL alt mismatch 5/5 | compliance=0
```

Catalog totals / 目录合计: 25 variant SKUs, 25 image rows, 25 PNG files, 32 CSV data rows (5 primary + 27 continuation).

## 4. Raw Check Evidence & Notes / 原始检查证据与备注

### 4.1 Domain 1 — CSV parse and Shopify multi-row rules / CSV 解析与多行规则

`shopify_products_import.csv` was decoded as UTF-8 (`encoding="utf-8"`, no BOM) and parsed with both `csv.reader` and `csv.DictReader`. The readers agree. Every row has 39 cells. The header matches the 39 canonical names in order, spelling, and casing, from `Handle` through `Status`.

CSV 以 UTF-8 解码（无 BOM），并用 `csv.reader` 与 `csv.DictReader` 各解析一次，两者一致。每行 39 列。表头与 39 个官方列名在顺序、拼写和大小写上完全一致，从 `Handle` 到 `Status`。

Primary row of each product: `Status` is `draft`, `Published` is `FALSE`, and `Title`, `Body (HTML)`, `Vendor`, `Product Category`, `Type`, `Tags`, `SEO Title`, and `SEO Description` are non-empty. Five primary rows, zero primary errors.

每个产品的主行：`Status` 为 `draft`，`Published` 为 `FALSE`，`Title`、`Body (HTML)`、`Vendor`、`Product Category`、`Type`、`Tags`、`SEO Title`、`SEO Description` 均非空。主行 5 条，主行错误 0。

Continuation rows keep `Handle` and leave these product-level fields empty: `Title`, `Body (HTML)`, `Vendor`, `Product Category`, `Type`, `Tags`, `Published`, `Option1 Name`, `Option2 Name`, `Option3 Name`, `Gift Card`, `SEO Title`, `SEO Description`, `Status`. Product-field leaks=0. The five handles are contiguous groups.

延续行保留 `Handle`，并把上述产品级字段留空。产品级字段泄漏=0。五个 Handle 各自连续成组。

Row classes / 行类型:

| Class / 类型 | Count / 数量 | Rule checked / 检查规则 |
| --- | ---: | --- |
| Primary / 主行 | 5 | Product fields populated; Status `draft`; Published `FALSE` |
| Combined continuation / 变体+图片延续行 | 13 | Product fields empty; variant identity and the full image triple both present |
| Image-only continuation / 仅图片延续行 | 7 | All variant columns empty (`Option1 Value`, `Variant SKU`, `Variant Price`, and the rest of the variant column set) |
| Variant-only continuation / 仅变体延续行 | 7 | `Image Src`, `Image Position`, and `Image Alt Text` empty |

Image-only variant leaks=0. Variant-only image leaks=0. Partial image rows=0. Blank continuation rows=0.

### 4.2 Domain 2 — SEO, handles, price, SKU / SEO、Handle、价格、SKU

The five CSV product handles equal the five `top5[].handle` values in `01_research/top5_seo_plan.json`. Every Handle cell matches `^[a-z0-9]+(?:-[a-z0-9]+)*$`.

Uniqueness is counted per product. Continuation rows repeat the product Handle, which is the Shopify multi-row format, so those repeats are not duplicate products. There are 5 unique product handles and 0 invalid handle strings.

Handle 的唯一性按产品计。延续行会重复该产品的 Handle，这是 Shopify 多行格式，不算重复产品。唯一产品 Handle 为 5，非法 Handle 为 0。

SEO limits apply to the five primary rows (continuation SEO cells are empty, already enforced in Domain 1):

| Handle | SEO Title length | SEO Description length |
| --- | ---: | ---: |
| stainless-steel-high-side-cat-litter-box | 53 | 146 |
| quiet-stainless-cat-water-fountain | 52 | 147 |
| offline-timer-automatic-cat-feeder | 55 | 144 |
| chafe-free-front-clip-dog-harness | 49 | 152 |
| stainless-steel-slow-feeder-bowl-set | 52 | 144 |

All five titles are non-empty and ≤ 60. All five descriptions are non-empty and ≤ 155. Longest title is 55. Longest description is 152.

All 25 `Variant SKU` values are unique. Every variant price is inside [25.00, 80.00]. The catalog span is 32.99–76.99. Every `Variant Compare At Price` is strictly greater than its `Variant Price`. sku_errors=0. price_errors=0.

25 个 `Variant SKU` 全部唯一。每个变体价格都在 [25.00, 80.00] 内，全目录为 32.99–76.99。每个 `Variant Compare At Price` 都严格大于对应的 `Variant Price`。

### 4.3 Domain 3 — prohibited terms / 禁用词

The term list is the union of every `forbidden_terms_to_avoid` array in `01_research/top5_seo_plan.json` plus these standard checks:

- Trademarks / 商标: `Litter-Robot`, `Veken`, `PETLIBRO`, `Catit`, `PetSafe`, `Ruffwear`, `Easy Walk`, `Outward Hound`, `Fun Feeder`, `Slo-Bowl`, `2 Hounds`, `Freedom No-Pull`, `Julius-K9`, `Amazon`, `Chewy`, `Fellow`, `Tushy`, `Dyson`, `Apple`, `Stanley`
- Claims / 宣称: `FDA approved`, `vet approved`, `vet recommended`, `vet prescribed`, `antimicrobial`, `antibacterial`, `sterilizes`, `kills bacteria`, `cures`, `heals`, `prevents kidney`, `prevents UTI`, `prevents bloat`, `prevents GDV`, `prevents tracheal`, `treats obesity`, `treats disease`, `treats diabetes`, `orthopedic`, `100% odor free`, `100% jam proof`, `stops pulling instantly`, `choke-proof`

After case-insensitive de-duplication the scan list is 79 phrases. Matching is a case-insensitive whole-word or whole-phrase regex (`\b`, internal whitespace flexible). HTML entities are unescaped before matching. The scan covers every cell of the import CSV and every string value in the five `02_content/*.json` files. Non-empty fields scanned=992. Violations=0. Built-in regex fixtures reported 0 errors, so a broken pattern did not produce this zero.

去重后为 79 个短语。匹配方式是不区分大小写的整词/整短语正则。匹配前会做 HTML 实体反转义。扫描范围是导入 CSV 的每个单元格，以及 5 个 `02_content/*.json` 里的每个字符串。非空字段 992 个，违规 0 条。

### 4.4 Domain 4 — images / 图片

Passed sub-checks / 已通过的子项:

- Each handle has Image Position set {1, 2, 3, 4, 5}, with no duplicate and no gap.
- Every CSV `Image Alt Text` is non-empty and `len` ≤ 125.
- Each `Image Src` yields `<handle>/<filename>`, and `03_images/<handle>/<filename>` exists.
- All 25 files start with PNG signature `\x89PNG\r\n\x1a\n`. IHDR was read with `struct` (`>II`). Every width and height is ≥ 512. Every file is larger than 50,000 bytes.
- `03_images/**/*.png` count is 25, equal to 25 CSV image rows. Orphans=0. Missing=0.
- Position, filename, and `03_images/<handle>/<filename>` match across the CSV, `02_content/<handle>.json` `images`, `03_images/image_prompts.json`, and `04_export/image_manifest.json`.
- Manifest `image_src` equals the CSV `Image Src`. Manifest `alt_text` equals the CSV `Image Alt Text`. Manifest `file_size_bytes` equals the file size on disk (mismatches=0).
- `image_prompts.json` width, height, and `file_size_bytes` equal IHDR and disk size (drift=0). That file has no `alt_text` field, so alt equality is not claimed against the prompt catalog.

Failed sub-check / 未通过的子项: exact alt-text correspondence with content. 25/25.

Verifier lines / 脚本逐条原文:

```text
stainless-steel-high-side-cat-litter-box position 1 01_hero_white_bg.png: content alt_text != CSV Image Alt Text
stainless-steel-high-side-cat-litter-box position 2 02_lifestyle_scene.png: content alt_text != CSV Image Alt Text
stainless-steel-high-side-cat-litter-box position 3 03_detail_closeup.png: content alt_text != CSV Image Alt Text
stainless-steel-high-side-cat-litter-box position 4 04_painpoint_comparison.png: content alt_text != CSV Image Alt Text
stainless-steel-high-side-cat-litter-box position 5 05_whats_included_care.png: content alt_text != CSV Image Alt Text
quiet-stainless-cat-water-fountain position 1 01_hero_white_bg.png: content alt_text != CSV Image Alt Text
quiet-stainless-cat-water-fountain position 2 02_lifestyle_scene.png: content alt_text != CSV Image Alt Text
quiet-stainless-cat-water-fountain position 3 03_detail_closeup.png: content alt_text != CSV Image Alt Text
quiet-stainless-cat-water-fountain position 4 04_painpoint_comparison.png: content alt_text != CSV Image Alt Text
quiet-stainless-cat-water-fountain position 5 05_whats_included_care.png: content alt_text != CSV Image Alt Text
offline-timer-automatic-cat-feeder position 1 01_hero_white_bg.png: content alt_text != CSV Image Alt Text
offline-timer-automatic-cat-feeder position 2 02_lifestyle_scene.png: content alt_text != CSV Image Alt Text
offline-timer-automatic-cat-feeder position 3 03_detail_closeup.png: content alt_text != CSV Image Alt Text
offline-timer-automatic-cat-feeder position 4 04_painpoint_comparison.png: content alt_text != CSV Image Alt Text
offline-timer-automatic-cat-feeder position 5 05_whats_included_care.png: content alt_text != CSV Image Alt Text
chafe-free-front-clip-dog-harness position 1 01_hero_white_bg.png: content alt_text != CSV Image Alt Text
chafe-free-front-clip-dog-harness position 2 02_lifestyle_scene.png: content alt_text != CSV Image Alt Text
chafe-free-front-clip-dog-harness position 3 03_detail_closeup.png: content alt_text != CSV Image Alt Text
chafe-free-front-clip-dog-harness position 4 04_painpoint_comparison.png: content alt_text != CSV Image Alt Text
chafe-free-front-clip-dog-harness position 5 05_whats_included_care.png: content alt_text != CSV Image Alt Text
stainless-steel-slow-feeder-bowl-set position 1 01_hero_white_bg.png: content alt_text != CSV Image Alt Text
stainless-steel-slow-feeder-bowl-set position 2 02_lifestyle_scene.png: content alt_text != CSV Image Alt Text
stainless-steel-slow-feeder-bowl-set position 3 03_detail_closeup.png: content alt_text != CSV Image Alt Text
stainless-steel-slow-feeder-bowl-set position 4 04_painpoint_comparison.png: content alt_text != CSV Image Alt Text
stainless-steel-slow-feeder-bowl-set position 5 05_whats_included_care.png: content alt_text != CSV Image Alt Text
```

Position 1 samples / 位置 1 样例 (positions 2–5 fail the same way on every handle / 每个产品的位置 2–5 同样失败):

| Handle | CSV and manifest alt | Content `images[].alt_text` |
| --- | --- | --- |
| stainless-steel-high-side-cat-litter-box | High-Sided Stainless Steel Cat Litter Box with Clip-On Splash Shield - image 1 | High-sided stainless steel cat litter box with clip-on splash shield on a white background |
| quiet-stainless-cat-water-fountain | Quiet Stainless Steel Cat Water Fountain with Carbon Filters - image 1 | Quiet stainless steel cat water fountain with gentle domed water stream on a white background |
| offline-timer-automatic-cat-feeder | Offline Timer Automatic Cat Feeder, No WiFi, with Stainless Steel Bowl - image 1 | Offline timer automatic cat feeder in matte warm white with stainless steel bowl on a white background |
| chafe-free-front-clip-dog-harness | Chafe-Free Front Clip No Pull Dog Harness, Padded and Reflective - image 1 | Padded front clip no pull dog harness in slate gray with front and back D-rings on a white background |
| stainless-steel-slow-feeder-bowl-set | Non-Slip Stainless Steel Slow Feeder Bowl Set for Dogs and Cats - image 1 | Two stainless steel slow feeder bowls with wave and swirl ridges on a white background |

The exported pattern is `{Title} - image {position}`. The content file stores a separate descriptive alt for the same filename and position.

导出侧的模式是 `{Title} - image {position}`。内容文件在同一文件名和位置上另存了一句描述性 alt。

### 4.5 Domain 5 — `--image-base-url` / 图片基址重写

The verifier invoked the builder with `subprocess` inside `tempfile.TemporaryDirectory()`:

```text
python 04_export/build_shopify_csv.py --image-base-url https://qa-test.example.com/media/ --output <temp_csv> --manifest-output <temp_manifest>
```

Result / 结果: exit code 0. 25 non-empty `Image Src` values. Each one starts with `https://qa-test.example.com/media/<handle>/` and the remainder is a single filename. Malformed `//` outside the `https://` scheme: 0. The temporary directory was removed. mtimes of the real CSV, manifest, builder, plan, prompts, and five content JSON files did not change (`upstream_mutated=false`).

退出码 0。25 条非空 `Image Src` 都以 `https://qa-test.example.com/media/<handle>/` 开头，后面只是一个文件名。`https://` 之外的畸形 `//` 为 0。临时目录已删除。真实 CSV、清单、构建脚本、计划、提示词和 5 个内容 JSON 的 mtime 没有变化。

### 4.6 Minor observations / 次要观察

These do not change the verdict / 下列各项不改变总判定:

- CSV product order is alphabetical: `chafe-free-front-clip-dog-harness`, `offline-timer-automatic-cat-feeder`, `quiet-stainless-cat-water-fountain`, `stainless-steel-high-side-cat-litter-box`, `stainless-steel-slow-feeder-bowl-set`. Plan rank order is `stainless-steel-high-side-cat-litter-box`, `quiet-stainless-cat-water-fountain`, `offline-timer-automatic-cat-feeder`, `chafe-free-front-clip-dog-harness`, `stainless-steel-slow-feeder-bowl-set`. The handle set matches. Shopify import does not require plan rank order, so this is not a hard failure. The builder reads `products` from the plan, and this plan stores the five handles under `top5`, so the builder falls through to a sorted handle list.
- PNG pixel size is not uniform. Litter box and fountain files are 1024×1024. Harness and slow-feeder files are 1254×1254. The feeder is 1024×1024 for positions 1–2 and 1254×1254 for positions 3–5. All of them clear the 512×512 floor. Prompt metadata matches those IHDR values.
- `image_prompts.json` has position, filename, path, width, height, and file size, and no alt text. Alt equality was required for the three artifacts that do store it: the CSV, the content JSON, and the manifest.

CSV 产品顺序是按 Handle 字母序，与计划排名不同，但 Handle 集合一致，因此不记为硬失败。PNG 像素尺寸不完全相同，但都大于等于 512×512，且与 `image_prompts.json` 中的宽高一致。`image_prompts.json` 没有 alt 字段；alt 一致性只在 CSV、内容 JSON 和 manifest 这三处之间判定。

### 4.7 What remains / 未完成项

The alt-text defect is still in the Stage 3 builder output. Fixing it means teaching `build_shopify_csv.py` to use `images[].alt_text` from `02_content/<handle>.json`, then regenerating the CSV and manifest. That work is outside this audit. Re-running `python 04_export/verify_export.py` repeats the metrics above; only the timestamp changes.

alt 缺陷仍留在第三阶段构建结果里。若要修复，需要让 `build_shopify_csv.py` 改用 `02_content/<handle>.json` 的 `images[].alt_text`，并重新生成 CSV 与 manifest。那不属于本次审计。再次运行 `python 04_export/verify_export.py` 会得到相同指标，只有时间戳会变。

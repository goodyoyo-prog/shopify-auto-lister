# MorrowPet Shopify 一键上传使用说明

本项目支持 **无需第三方图床、零外部 Python 依赖** 的一键上架。直接双击项目根目录的 `一键上传Shopify.bat` 即可运行。

## 方式一：一键 API 直传（推荐，自动上传 25 张本地高清图 + 精确官方类目）

1. 在 Shopify 后台（或 Shopify Dev Dashboard）创建一个自建应用并安装到你的店铺，勾选权限：
   - `write_products`、`read_products`
   - `write_files`、`read_files`
   - `read_locations`（可选，勾选后会同步写入默认库存 `100`）
2. 双击 `一键上传Shopify.bat` 选择 **`[1]`**（或复制 `.env.local.example` 为 `.env.local` 填入店铺域名与 Token / Client ID + Secret）。
3. 工具会自动完成：
   - 通过 `stagedUploadsCreate` 将 `03_images/` 下的 25 张本地 PNG 直接上传至 Shopify CDN
   - 通过 `productSet` 幂等创建/更新 5 个 **Draft（草稿）** 商品，自动绑定 5 个精确官方 `TaxonomyCategory` GID、25 个变体（SKU / 价格 / 划线价 / 克重）、SEO Title/Description、HTML 详情页与 25 条图片 Alt Text
   - 在 `04_export/upload_result.json` 输出所有商品的 Shopify 后台直达链接

命令行直跑示例：
```powershell
# 预演检查（不联网）
python 04_export/upload_to_shopify.py --dry-run

# 一键上传为草稿商品（默认 DRAFT，幂等可重复运行）
python 04_export/upload_to_shopify.py
```

## 方式二：无 API 方案（Shopify Files + 一键生成带图 CSV）

1. 打开 Shopify 后台 **Content → Files（内容 → 文件）**，全选拖入本地文件夹 `04_export/shopify_files_upload/` 里的全部 25 张 PNG（已按 `<handle>__<filename>` 命名防冲突）。
2. 复制任意一张刚上传图片的完整链接。
3. 双击 `一键上传Shopify.bat` 选择 **`[3]`** 并粘贴该链接，工具会自动重写 `04_export/shopify_products_import.csv`。
4. 进入 **Shopify Admin → Products → Import** 导入该 CSV（若已导入过旧草稿，请勾选 **Overwrite products with matching handles**）。

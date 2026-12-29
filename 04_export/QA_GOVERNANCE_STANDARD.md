# Shopify 自动化上架流水线 — 三层独立审查机制（QA Governance Standard）

为彻底杜绝「CSV 类目报错、占位图链接导入失败、AI 生图模具/配件穿帮、图文 Alt 不符、SEO 生硬堆词」等问题，今后所有 Shopify 自动化上架流水线统一执行 **三层独立审查门（3-Gate QA）**，明确分工、缺一不可。

---

## Gate A：程序化硬规范审查（Stage 4A — 独立代码/推理 Worker，如 `grok` / `dsh`）

**审查方式**：只读运行 `python 04_export/verify_export.py --check-live-urls`（退出码必须为 `0`）。

| 检查域 | 硬指标（任一不通过即阻断交付） |
| --- | --- |
| **1. CSV 结构与官方表头** | UTF-8 无报错解析；39 列严格匹配 Shopify 官方模板；延续行无产品字段泄漏、仅图行无变体字段泄漏 |
| **2. SEO / Handle / 定价** | Handle 唯一且 `^[a-z0-9-]+$`；`SEO Title ≤ 60`、`SEO Description ≤ 155`；SKU 全局唯一；价格严格在目标区间且 `Compare At Price > Price` |
| **3. 商标与医疗合规** | 合并选品禁词表与通用品牌/FDA/FTC 医疗宣称词，全量 CSV + JSON 扫描 **0 违规** |
| **4. 图像文件 1:1 对应** | 本地 PNG 魔数/分辨率/大小、`image_prompts.json`、`image_manifest.json`、CSV `Position / Alt Text` 100% 一致，0 孤儿图 |
| **5. Shopify 平台上线硬门禁（新增）** | ① `Product Category` 100% 校验匹配官方 `Shopify/product-taxonomy`；② 所有变体 `Variant Image` 均有效绑定同品图片；③ 禁止默认占位域名（如 `cdn.morrowpet.com`），实测所有 25 条 `Image Src` 公网返回 `HTTP 200/206` 且首字节为真实 PNG；④ 卖点小标题防关键词堆砌校验 + 移动端 `<details>` 折叠结构检查 |

---

## Gate B：多模态视觉与图文真实性审查（Stage 4B — 带视觉能力的独立 Worker，如 `antigravity / Gemini Neon` 或 `codex / GPT-6.1 Terra`）

**为什么必须单独设这一关**：纯文本/脚本只能校验「PNG 文件有效」，无法看出「图 4 把两个独立碗画成了连体 8 字碗」或「图 5 少画了 1 个硅胶圈」。

**审查动作**：审查 Worker 必须真正读取并逐品并排检视全部 5 张图，对照 `02_content/<handle>.json` 输出视觉质检表，发现以下任一缺陷立即打回重出：
1. **跨图工业设计一致性**：5 张图中的产品轮廓、颜色、纹路模具、按键数量、出水口结构、碗形状必须完全一致（以 `02_lifestyle_scene` 或 `01_hero_white_bg` 为基准锚点）。
2. **配件数量与变体一致性**：平铺图（`05_whats_included_care`）的配件种类/个数必须与 `What's in the Box` 文案 100% 匹配；基础版不包含的赠品/垫子必须在变体名称与 `Variant Image` 上清晰区分。
3. **图文 Alt 真实性**：每一张图的 `alt_text` 必须忠实描述**实际生成的画面内容**（禁止先写死 Alt 再出不同场景的图）。
4. **零 AI 瑕疵**：无扭曲变形、无乱码文字、无第三方商标/水印。

---

## Gate C：本土 DTC 转化质感与上线前终审（Coordinator 汇总 + 商家确认门）

**审查重点**：
1. **店铺级品牌一致性**：确认 `Vendor` / 文案品牌名与店铺真实域名、店铺首页在售类目一致（清理无关测试品）。
2. **原生英文 DTC 质感**：卖点小标题面向真实消费者痛点与利益（非长尾词硬凑），含清晰 **Shipping & 30-Day Returns** 信任背书与移动端折叠排版。
3. **线上发布前实测**：CSV 勾选覆盖导入后，先用店铺后台预览核对移动端排版与变体切图，再统一切换 `Draft → Active` 并勾选 `Online Store` 渠道正式上线。

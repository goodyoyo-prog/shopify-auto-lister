@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   MorrowPet Shopify 一键上传工具（5 商品 + 25 高清图）
echo ========================================================
echo.
echo   [1] 一键直传 Shopify 后台（API 自动传图 + 官方类目 + 草稿商品）
echo   [2] 预演校验（Dry-Run，仅检查本地数据与载荷，不联网）
echo   [3] 无 API 方案：粘贴 Shopify Files 图片链接，一键生成带图 CSV
echo.
set /p CHOICE=请选择模式 [1/2/3，默认 1]: 
if "%CHOICE%"=="" set CHOICE=1

if "%CHOICE%"=="1" (
    python 04_export\upload_to_shopify.py --mode api --status DRAFT
    goto :done
)
if "%CHOICE%"=="2" (
    python 04_export\upload_to_shopify.py --mode api --dry-run
    goto :done
)
if "%CHOICE%"=="3" (
    python 04_export\upload_to_shopify.py --mode csv
    goto :done
)

echo 无效选择: %CHOICE%

:done
echo.
pause

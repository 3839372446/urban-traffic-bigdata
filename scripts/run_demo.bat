@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo === 城市交通网流量分析系统 一键运行 ===
python -m src.pipeline
if errorlevel 2 (
  echo [FAIL] 高峰核对未通过，请查看 outputs\run_report.md
  exit /b 2
)
echo [PASS] 运行完成，请打开 outputs\run_report.html 查看报告
pause

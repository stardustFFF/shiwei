# -*- mode: python ; coding: utf-8 -*-
# 拾微（Shiwei）独立分发版：单 exe（onedir）+ 内置 seed 示例资源 + 静态资源
import os

SRC_MODULES = [
    'serve_digest', 'fulltext', 'inject_panel', 'cloud_sync', 'product', 'console_ui',
    'run_pipeline', 'fetch_pubmed', 'summarize', 'generate_digest', 'generate_html',
    'export_pdf', 'ensure_ollama', 'backup_data', 'weekly_check', 'zotero_sync',
    'ai_assistant', 'journal_metrics', 'generate_reader', 'common',
]

a = Analysis(
    ['src/lit_app.py'],
    pathex=['src'],
    binaries=[],
    datas=[('src/static', 'static'), ('seed', 'seed')],
    hiddenimports=SRC_MODULES,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['webview', 'tkinter', 'matplotlib', 'numpy', 'pandas', 'scipy'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Shiwei',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/litassistant.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Shiwei',
)

#!/usr/bin/env sh
# Teslim dokümanlarını Markdown'dan Word'e çevirir (her sayfada "TEST VERİSİ" alt bilgisi).
# Kullanım: sh tools/export_docs.sh   →  docs/word/*.docx
set -e
cd "$(dirname "$0")/.."
mkdir -p docs/word
for f in KURULUM MIMARI PROMPTS DEGERLENDIRME_SETI DEGERLENDIRME_RAPORU GIRDI_CIKTI_ORNEKLERI; do
  [ -f "docs/$f.md" ] || continue
  pandoc "docs/$f.md" -f gfm -t docx --reference-doc=tools/reference.docx --resource-path=docs -o "docs/word/$f.docx"
  echo "docs/word/$f.docx"
done

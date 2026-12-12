// Bilgi tabanı Markdown dosyalarını kurumsal görünümlü Word (.docx) dokümanlarına çevirir.
// Kullanım: node build_kb_docs.js <md_klasoru> <cikti_klasoru>
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, Header, Footer,
  AlignmentType, LevelFormat, HeadingLevel, BorderStyle, WidthType, ShadingType,
  PageNumber, TabStopType, VerticalAlign,
} = require("docx");

const [, , mdDir, outDir] = process.argv;
fs.mkdirSync(outDir, { recursive: true });

const BRAND = "0E7C66";      // Şarjova yeşili
const DARK = "1F2933";
const MUTED = "6B7280";
const LIGHT = "E8F4F1";
const FONT = "Arial";
const CONTENT_W = 9026;      // A4 genişliği - 2 x 1 inç kenar boşluğu (DXA)

// Doküman künyesi: numara ve sorumlu birim
const META = {
  "01": "Müşteri Deneyimi", "02": "Fiyatlandırma", "03": "Ürün Yönetimi",
  "04": "Finans", "05": "Finans", "06": "Teknik Operasyon", "07": "Teknik Operasyon",
  "08": "Müşteri Deneyimi", "09": "Teknik Operasyon", "10": "Ürün Yönetimi",
  "11": "Hukuk ve KVKK", "12": "Saha Operasyonları",
};

// **kalın** biçimini destekleyen basit satır içi ayrıştırıcı
function runs(text, opts = {}) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g).filter(Boolean);
  return parts.map((p) =>
    p.startsWith("**")
      ? new TextRun({ text: p.slice(2, -2), bold: true, font: FONT, ...opts })
      : new TextRun({ text: p, font: FONT, ...opts })
  );
}

const thin = { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB" };
const cellBorders = { top: thin, bottom: thin, left: thin, right: thin };

function makeTable(rows, { headerFill = BRAND, headerColor = "FFFFFF", widths } = {}) {
  const cols = rows[0].length;
  const colW = widths || Array(cols).fill(Math.floor(CONTENT_W / cols));
  colW[cols - 1] += CONTENT_W - colW.reduce((a, b) => a + b, 0);
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA },
    columnWidths: colW,
    rows: rows.map((r, i) =>
      new TableRow({
        tableHeader: i === 0,
        children: r.map((c, j) =>
          new TableCell({
            width: { size: colW[j], type: WidthType.DXA },
            borders: cellBorders,
            verticalAlign: VerticalAlign.CENTER,
            shading: i === 0
              ? { fill: headerFill, type: ShadingType.CLEAR, color: "auto" }
              : i % 2 === 0 ? { fill: "F9FAFB", type: ShadingType.CLEAR, color: "auto" } : undefined,
            margins: { top: 90, bottom: 90, left: 120, right: 120 },
            children: [new Paragraph({
              children: runs(c.trim(), i === 0 ? { bold: true, color: headerColor, size: 20 } : { size: 20, color: DARK }),
            })],
          })
        ),
      })
    ),
  });
}

// Her dokümanın başında görünen "TEST VERİSİ" uyarı kutusu.
// Not: app/ingest.py bu kutuyu "TEST VERİSİ" ile başlamasından tanır ve chunk'lara almaz.
function makeTestNotice() {
  const orange = { style: BorderStyle.SINGLE, size: 8, color: "D97706" };
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA },
    columnWidths: [CONTENT_W],
    rows: [new TableRow({ children: [new TableCell({
      width: { size: CONTENT_W, type: WidthType.DXA },
      borders: { top: orange, bottom: orange, left: { style: BorderStyle.SINGLE, size: 36, color: "D97706" }, right: orange },
      shading: { fill: "FFF4CE", type: ShadingType.CLEAR, color: "auto" },
      margins: { top: 120, bottom: 120, left: 180, right: 180 },
      children: [new Paragraph({ children: [
        new TextRun({ text: "TEST VERİSİ — ", bold: true, font: FONT, size: 20, color: "92400E" }),
        new TextRun({ text: "Bu doküman ödev amaçlı hazırlanmış kurgusal test verisidir. Şarjova adlı şirket, "
          + "0850 000 86 58 telefon numarası, e-posta adresleri, fiyatlar ve kurallar gerçek değildir; "
          + "gerçek bir kurum veya kişiyi temsil etmez.", font: FONT, size: 20, color: "92400E" }),
      ] })],
    })] })],
  });
}

function build(mdFile) {
  const base = path.basename(mdFile, ".md");
  const num = base.slice(0, 2);
  const lines = fs.readFileSync(mdFile, "utf8").split(/\r?\n/);
  const title = lines.find((l) => l.startsWith("# ")).slice(2).trim();
  const docNo = `SJV-KB-${num}`;

  const body = [];
  // Başlık + künye tablosu
  body.push(new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun({ text: title, font: FONT })] }));
  body.push(makeTable(
    [["Doküman No", "Sürüm", "Yürürlük Tarihi", "Sorumlu Birim"], [docNo, "1.0", "01.12.2026", META[num] || "-"]],
    { headerFill: LIGHT, headerColor: BRAND }
  ));
  body.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
  body.push(makeTestNotice());
  body.push(new Paragraph({ spacing: { after: 120 }, children: [] }));

  let numInstance = 0;
  let inNumbered = false;
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const t = line.trim();
    if (!t || t.startsWith("# ") || t.startsWith(">")) { // başlık zaten yazıldı; not altbilgide
      if (!t) inNumbered = false;
      i++; continue;
    }
    if (t.startsWith("## ")) {
      body.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text: t.slice(3), font: FONT })] }));
      inNumbered = false; i++; continue;
    }
    if (t.startsWith("|")) { // Markdown tablosu
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        const cells = lines[i].trim().slice(1, -1).split("|");
        if (!cells.every((c) => /^\s*:?-+:?\s*$/.test(c))) rows.push(cells);
        i++;
      }
      body.push(makeTable(rows));
      body.push(new Paragraph({ spacing: { after: 60 }, children: [] }));
      continue;
    }
    if (t.startsWith("- ")) {
      body.push(new Paragraph({ numbering: { reference: "bullets", level: 0 }, spacing: { after: 80 }, children: runs(t.slice(2), { size: 22, color: DARK }) }));
      i++; continue;
    }
    const m = t.match(/^\d+\.\s+(.*)$/);
    if (m) {
      if (!inNumbered) { numInstance++; inNumbered = true; }
      body.push(new Paragraph({ numbering: { reference: "steps", level: 0, instance: numInstance }, spacing: { after: 80 }, children: runs(m[1], { size: 22, color: DARK }) }));
      i++; continue;
    }
    body.push(new Paragraph({ spacing: { after: 140, line: 300 }, children: runs(t, { size: 22, color: DARK }) }));
    i++;
  }

  const header = new Header({
    children: [new Paragraph({
      tabStops: [{ type: TabStopType.RIGHT, position: CONTENT_W }],
      border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: BRAND, space: 4 } },
      children: [
        new TextRun({ text: "Şarj", bold: true, font: FONT, size: 26, color: DARK }),
        new TextRun({ text: "ova", bold: true, font: FONT, size: 26, color: BRAND }),
        new TextRun({ text: "   Müşteri Bilgi Dokümanı", font: FONT, size: 18, color: MUTED }),
        new TextRun({ text: `\t${docNo}`, font: FONT, size: 18, color: MUTED }),
      ],
    })],
  });
  const footer = new Footer({
    children: [new Paragraph({
      tabStops: [{ type: TabStopType.RIGHT, position: CONTENT_W }],
      border: { top: { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB", space: 4 } },
      children: [
        new TextRun({ text: "TEST VERİSİ · Şarjova kurgusal bir şirkettir · Ödev amaçlı içerik", font: FONT, size: 16, color: MUTED }),
        new TextRun({ children: ["\tSayfa ", PageNumber.CURRENT, " / ", PageNumber.TOTAL_PAGES], font: FONT, size: 16, color: MUTED }),
      ],
    })],
  });

  const doc = new Document({
    creator: "Şarjova",
    title,
    styles: {
      default: { document: { run: { font: FONT, size: 22 } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", next: "Normal",
          run: { font: FONT, size: 40, bold: true, color: DARK },
          paragraph: { spacing: { before: 120, after: 200 }, keepNext: true } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 28, bold: true, color: BRAND },
          paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, outlineLevel: 0 } },
      ],
    },
    numbering: {
      config: [
        { reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] },
        { reference: "steps", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 720, hanging: 360 } } } }] },
      ],
    },
    sections: [{
      properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1440, right: 1440, bottom: 1440, left: 1440, header: 600, footer: 600 } } },
      headers: { default: header },
      footers: { default: footer },
      children: body,
    }],
  });

  return Packer.toBuffer(doc).then((buf) => {
    const out = path.join(outDir, `${base}.docx`);
    fs.writeFileSync(out, buf);
    console.log("OK", out);
  });
}

const files = fs.readdirSync(mdDir).filter((f) => f.endsWith(".md")).sort();
Promise.all(files.map((f) => build(path.join(mdDir, f)))).catch((e) => { console.error(e); process.exit(1); });

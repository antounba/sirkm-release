import io
from datetime import datetime
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak,
)

from .database import DATA_DIR

BULAN_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Ags", "Sep", "Okt", "Nov", "Des"]


def _fmt_num(n: int | float) -> str:
    return f"{int(n):,}".replace(",", ".")


def _fmt_rp(n: int | float) -> str:
    return f"Rp {_fmt_num(n)}"


def _fmt_date(iso_str: str) -> str:
    if not iso_str:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_str[:10])
        return dt.strftime("%d/%m/%Y")
    except Exception:
        return iso_str


def _logo_flowable(logo_filename: str, size_mm: float = 14) -> Image | Paragraph:
    if logo_filename:
        p = DATA_DIR / "uploads" / logo_filename
        if p.is_file():
            try:
                return Image(str(p), width=size_mm * mm, height=size_mm * mm, kind="proportional")
            except Exception:
                pass
    return Paragraph("", ParagraphStyle("empty"))


def _kop_surat(settings_info: dict, page_width_pt: float) -> Table:
    logo = _logo_flowable(settings_info.get("logo", ""), size_mm=14)
    title_style = ParagraphStyle(
        "KopTitle", fontName="Helvetica-Bold", fontSize=13, leading=15, alignment=TA_CENTER,
    )
    addr_style = ParagraphStyle(
        "KopAddr", fontName="Helvetica-Oblique", fontSize=8, leading=10, alignment=TA_CENTER, textColor=colors.HexColor("#334155"),
    )
    org_name = (settings_info.get("nama_organisasi") or "RKM & IURAN RT.06").upper()
    alamat = (settings_info.get("alamat") or "").replace("\r\n", " ").replace("\n", " ")

    kop_text = [Paragraph(org_name, title_style)]
    if alamat.strip():
        kop_text.append(Paragraph(alamat, addr_style))

    t = Table([[logo, kop_text, ""]], colWidths=[18 * mm, page_width_pt - 36 * mm, 18 * mm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, 0), "LEFT"),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, colors.black),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
        ("TOPPADDING", (0, 0), (-1, 0), 0),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return t


def build_daftar_pembayaran_pdf(data: dict) -> bytes:
    buf = io.BytesIO()
    page_w, page_h = landscape(A4)
    margin_lr = 8 * mm
    margin_tb = 6 * mm
    usable_w = page_w - (2 * margin_lr)

    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=margin_tb,
        bottomMargin=margin_tb,
    )

    s_info = data.get("settings") or {}
    warga_list = data.get("warga") or []
    tahun = data.get("tahun")
    rekap_legend = data.get("rekap_legend") or []
    biaya = data.get("biaya_per_bulan", 10000)

    # 9 baris per halaman agar penuh rapi dan pas A4 Landscape
    rows_per_page = 9
    chunks = [warga_list[i:i + rows_per_page] for i in range(0, len(warga_list), rows_per_page)] or [[]]
    total_pages = len(chunks)

    st_sub = ParagraphStyle("SubTitle", fontName="Helvetica-Bold", fontSize=10, leading=12, alignment=TA_CENTER)
    st_hdr = ParagraphStyle("Hdr", fontName="Helvetica-Bold", fontSize=7.5, leading=9, alignment=TA_CENTER)
    st_cell_c = ParagraphStyle("CellC", fontName="Helvetica", fontSize=7, leading=8.5, alignment=TA_CENTER)
    st_cell_b = ParagraphStyle("CellB", fontName="Helvetica-Bold", fontSize=7, leading=8.5, alignment=TA_LEFT)
    st_cell_r = ParagraphStyle("CellR", fontName="Helvetica-Bold", fontSize=7.5, leading=9, alignment=TA_RIGHT)
    st_tgl = ParagraphStyle("Tgl", fontName="Helvetica", fontSize=5.8, leading=7, alignment=TA_LEFT)
    st_nom = ParagraphStyle("Nom", fontName="Helvetica-Bold", fontSize=6.8, leading=8, alignment=TA_LEFT)
    st_tgl_empty = ParagraphStyle("TglE", fontName="Helvetica", fontSize=5.8, leading=7, alignment=TA_LEFT, textColor=colors.HexColor("#94a3b8"))
    st_nom_empty = ParagraphStyle("NomE", fontName="Helvetica", fontSize=6.8, leading=8, alignment=TA_LEFT, textColor=colors.HexColor("#94a3b8"))
    st_leg_hdr = ParagraphStyle("LegH", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=colors.HexColor("#334155"))
    st_leg_item = ParagraphStyle("LegI", fontName="Helvetica", fontSize=6.8, leading=8.5)
    st_foot = ParagraphStyle("Foot", fontName="Helvetica-Oblique", fontSize=7, leading=9, textColor=colors.HexColor("#475569"))
    st_sign = ParagraphStyle("Sign", fontName="Helvetica-Bold", fontSize=7.5, leading=9.5, alignment=TA_CENTER)

    # Lebar kolom total = usable_w (~281mm)
    w_no = 7 * mm
    w_id = 9 * mm
    w_nama = 37 * mm
    w_tot = 17 * mm
    w_sisa = 17 * mm
    w_bln = (usable_w - (w_no + w_id + w_nama + w_tot + w_sisa)) / 12.0
    col_widths = [w_no, w_id, w_nama] + [w_bln] * 12 + [w_tot, w_sisa]

    elements = []
    for p_idx, page_warga in enumerate(chunks):
        elements.append(_kop_surat(s_info, usable_w))
        elements.append(Spacer(1, 2 * mm))
        elements.append(Paragraph(f"<u>DAFTAR PEMBAYARAN IURAN TAHUN {tahun}</u>", st_sub))
        elements.append(Spacer(1, 2 * mm))

        table_data = [[
            Paragraph("No", st_hdr),
            Paragraph("ID", st_hdr),
            Paragraph("Nama Warga", st_hdr),
            *[Paragraph(b, st_hdr) for b in BULAN_SHORT[1:]],
            Paragraph("Total", st_hdr),
            Paragraph("Sisa", st_hdr),
        ]]

        style_cmds = [
            ("GRID", (0, 0), (-1, -1), 0.7, colors.black),
            ("BOX", (0, 0), (-1, -1), 1.2, colors.black),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]

        row_heights = [7 * mm]
        for r_idx, w in enumerate(page_warga, start=1):
            no = p_idx * rows_per_page + r_idx
            row_cells = [
                Paragraph(str(no), st_cell_c),
                Paragraph(f"<b>{w['id']}</b>", st_cell_c),
                Paragraph(str(w["nama"]).upper(), st_cell_b),
            ]
            for m in range(1, 13):
                cell = w["bulan"].get(str(m))
                if cell:
                    row_cells.append([
                        Paragraph(f"Tgl:{cell['tgl_short']}", st_tgl),
                        Paragraph(_fmt_num(cell["jumlah"]), st_nom),
                    ])
                    style_cmds.append(("BACKGROUND", (2 + m, r_idx), (2 + m, r_idx), colors.HexColor(cell["color"])))
                else:
                    row_cells.append([
                        Paragraph("Tgl: -", st_tgl_empty),
                        Paragraph("-", st_nom_empty),
                    ])

            row_cells.append(Paragraph(_fmt_num(w["total_bayar"]), st_cell_r))
            if w["sisa"] > 0:
                row_cells.append(Paragraph(f"<font color='#991b1b'><b>{_fmt_num(w['sisa'])}</b></font>", st_cell_c))
                style_cmds.append(("BACKGROUND", (16, r_idx), (16, r_idx), colors.HexColor("#fee2e2")))
            else:
                row_cells.append(Paragraph("<font color='#166534'><b>LUNAS</b></font>", st_cell_c))
                style_cmds.append(("BACKGROUND", (16, r_idx), (16, r_idx), colors.HexColor("#dcfce7")))

            table_data.append(row_cells)
            row_heights.append(13.5 * mm)

        tbl = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
        tbl.setStyle(TableStyle(style_cmds))
        elements.append(tbl)
        elements.append(Spacer(1, 2.5 * mm))

        if rekap_legend:
            elements.append(Paragraph("KETERANGAN WARNA TRANSAKSI (TANGGAL BAYAR):", st_leg_hdr))
            legend_cells = []
            row_buf = []
            for lg in rekap_legend[:18]:
                swatch = Table([[""]], colWidths=[3.5 * mm], rowHeights=[3.5 * mm])
                swatch.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (0, 0), colors.HexColor(lg["color"])),
                    ("BOX", (0, 0), (0, 0), 0.5, colors.black),
                ]))
                txt = Paragraph(
                    f"<b>{lg['tgl_formatted']}</b>: {lg['total_tx']}x{_fmt_num(biaya)} = <b>{_fmt_rp(lg['total_nominal'])}</b>",
                    st_leg_item,
                )
                row_buf.extend([swatch, txt])
                if len(row_buf) == 6:
                    legend_cells.append(row_buf)
                    row_buf = []
            if row_buf:
                while len(row_buf) < 6:
                    row_buf.append("")
                legend_cells.append(row_buf)
            if legend_cells:
                col_w_leg = [5 * mm, (usable_w / 3) - 5 * mm] * 3
                leg_tbl = Table(legend_cells, colWidths=col_w_leg)
                leg_tbl.setStyle(TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 1),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]))
                elements.append(leg_tbl)

        elements.append(Spacer(1, 2 * mm))
        bendahara = s_info.get("bendahara") or "-"
        foot_left = Paragraph(
            f"Halaman {p_idx + 1}/{total_pages} | Total Warga: {len(warga_list)} | Dicetak: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            st_foot,
        )
        foot_right = (
            Paragraph(f"Bendahara,<br/><br/><br/><u>{bendahara.upper()}</u>", st_sign)
            if (p_idx + 1) == total_pages
            else Paragraph("", st_foot)
        )
        foot_tbl = Table([[foot_left, foot_right]], colWidths=[usable_w - 50 * mm, 50 * mm])
        foot_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        elements.append(foot_tbl)

        if p_idx + 1 < total_pages:
            elements.append(PageBreak())

    doc.build(elements)
    return buf.getvalue()


def build_realisasi_pdf(ringkasan: dict) -> bytes:
    buf = io.BytesIO()
    page_w, _ = A4
    margin = 14 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm, bottomMargin=12 * mm)
    st_h = ParagraphStyle("H", fontName="Helvetica-Bold", fontSize=12, leading=15, alignment=TA_CENTER)
    st_sub = ParagraphStyle("Sub", fontName="Helvetica-Bold", fontSize=9, leading=12, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_th = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.white)
    st_th_r = ParagraphStyle("THR", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TD", fontName="Helvetica", fontSize=9.5, leading=13)
    st_td_r = ParagraphStyle("TDR", fontName="Helvetica-Bold", fontSize=9.5, leading=13, alignment=TA_RIGHT)
    st_tot = ParagraphStyle("Tot", fontName="Helvetica-Bold", fontSize=10, leading=13)
    st_tot_r = ParagraphStyle("TotR", fontName="Helvetica-Bold", fontSize=10.5, leading=13, alignment=TA_RIGHT, textColor=colors.HexColor("#00529C"))
    st_sign = ParagraphStyle("Sign", fontName="Helvetica-Bold", fontSize=9, leading=12, alignment=TA_CENTER)

    elements = [
        _kop_surat(ringkasan, usable_w),
        Spacer(1, 6 * mm),
        Paragraph("LAPORAN REALISASI KAS KEUANGAN", st_h),
        Paragraph(f"Per Tanggal: {_fmt_date(ringkasan.get('tanggal', ''))}", st_sub),
        Spacer(1, 6 * mm),
    ]

    rt = ringkasan.get("kas_rt") or {}
    ys = ringkasan.get("kas_yasinan") or {}
    rows = [
        [Paragraph("Deskripsi Anggaran", st_th), Paragraph("Jumlah", st_th_r)],
        [Paragraph("1. Total Iuran Warga", st_td), Paragraph(_fmt_rp(rt.get("total_iuran", 0)), st_td_r)],
        [Paragraph("2. Pemasukan Kas Lainnya", st_td), Paragraph(_fmt_rp(rt.get("kas_masuk", 0)), st_td_r)],
        [Paragraph("3. Total Pengeluaran Kas", st_td), Paragraph(f"- {_fmt_rp(rt.get('kas_keluar', 0))}", st_td_r)],
        [Paragraph("SALDO KAS AKHIR (RT & IURAN)", st_tot), Paragraph(_fmt_rp(rt.get("saldo", 0)), st_tot_r)],
        [Paragraph("Saldo Kas Yasinan (Terpisah)", st_td), Paragraph(_fmt_rp(ys.get("saldo", 0)), st_td_r)],
    ]
    tbl = Table(rows, colWidths=[usable_w * 0.65, usable_w * 0.35])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("BACKGROUND", (0, 4), (-1, 4), colors.HexColor("#eff6ff")),
        ("BACKGROUND", (0, 5), (-1, 5), colors.HexColor("#ecfdf5")),
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(tbl)
    elements.append(Spacer(1, 14 * mm))

    ketua = (ringkasan.get("ketua") or "-").upper()
    bendahara = (ringkasan.get("bendahara") or "-").upper()
    sign_tbl = Table([[
        Paragraph(f"Mengetahui,<br/>Ketua<br/><br/><br/><br/><u>{ketua}</u>", st_sign),
        Paragraph(f"Tgl: {datetime.now().strftime('%d/%m/%Y')}<br/>Bendahara Keuangan<br/><br/><br/><br/><u>{bendahara}</u>", st_sign),
    ]], colWidths=[usable_w * 0.5, usable_w * 0.5])
    elements.append(sign_tbl)

    doc.build(elements)
    return buf.getvalue()


def build_detail_pdf(detail: dict) -> bytes:
    buf = io.BytesIO()
    page_w, _ = A4
    margin = 12 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm, bottomMargin=12 * mm)
    s_info = detail.get("settings") or {}
    jenis = detail.get("jenis", "detail")
    title = "LAPORAN MUTASI DETAIL TRANSAKSI" if jenis == "detail" else "LAPORAN REKAP KAS HARIAN"

    st_h = ParagraphStyle("H", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle("Sub", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_th = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white)
    st_th_r = ParagraphStyle("THR", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TD", fontName="Helvetica", fontSize=8, leading=10)
    st_td_r = ParagraphStyle("TDR", fontName="Helvetica-Bold", fontSize=8, leading=10, alignment=TA_RIGHT)

    elements = [
        _kop_surat(s_info, usable_w),
        Spacer(1, 4 * mm),
        Paragraph(title, st_h),
        Paragraph(f"Periode: {_fmt_date(detail.get('tgl_mulai', ''))} s/d {_fmt_date(detail.get('tgl_selesai', ''))}", st_sub),
        Spacer(1, 4 * mm),
    ]

    sum_tbl = Table([[
        Paragraph(f"<b>Masuk Periode:</b> {_fmt_rp(detail.get('total_masuk', 0))}", st_td),
        Paragraph(f"<b>Keluar Periode:</b> {_fmt_rp(detail.get('total_keluar', 0))}", st_td),
        Paragraph(f"<b>Saldo Akhir:</b> {_fmt_rp(detail.get('saldo_akhir', 0))}", st_td),
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sum_tbl)
    elements.append(Spacer(1, 4 * mm))

    if jenis == "detail":
        cols = [22 * mm, usable_w - 94 * mm, 24 * mm, 24 * mm, 24 * mm]
        rows = [[
            Paragraph("Tanggal", st_th),
            Paragraph("Uraian / Keterangan", st_th),
            Paragraph("Masuk", st_th_r),
            Paragraph("Keluar", st_th_r),
            Paragraph("Saldo", st_th_r),
        ], [
            Paragraph(f"Sblm {_fmt_date(detail.get('tgl_mulai', ''))}", st_td),
            Paragraph("<i>Saldo Awal Terbawa</i>", st_td),
            Paragraph("-", st_td_r),
            Paragraph("-", st_td_r),
            Paragraph(_fmt_num(detail.get("saldo_awal", 0)), st_td_r),
        ]]
        for it in detail.get("items", []):
            rows.append([
                Paragraph(_fmt_date(it.get("tgl", "")), st_td),
                Paragraph(f"<font size='6.5' color='#64748b'>{it.get('sumber', '')}</font><br/>{it.get('keterangan', '')}", st_td),
                Paragraph(_fmt_num(it["masuk"]) if it.get("masuk", 0) > 0 else "-", st_td_r),
                Paragraph(_fmt_num(it["keluar"]) if it.get("keluar", 0) > 0 else "-", st_td_r),
                Paragraph(_fmt_num(it.get("saldo", 0)), st_td_r),
            ])
    else:
        cols = [usable_w - 90 * mm, 30 * mm, 30 * mm, 30 * mm]
        rows = [[
            Paragraph("Tanggal", st_th),
            Paragraph("Masuk", st_th_r),
            Paragraph("Keluar", st_th_r),
            Paragraph("Saldo", st_th_r),
        ], [
            Paragraph(f"Sebelum {_fmt_date(detail.get('tgl_mulai', ''))} (Saldo Awal)", st_td),
            Paragraph("-", st_td_r),
            Paragraph("-", st_td_r),
            Paragraph(_fmt_num(detail.get("saldo_awal", 0)), st_td_r),
        ]]
        for it in detail.get("items", []):
            rows.append([
                Paragraph(_fmt_date(it.get("tgl", "")), st_td),
                Paragraph(_fmt_num(it["masuk"]) if it.get("masuk", 0) > 0 else "-", st_td_r),
                Paragraph(_fmt_num(it["keluar"]) if it.get("keluar", 0) > 0 else "-", st_td_r),
                Paragraph(_fmt_num(it.get("saldo", 0)), st_td_r),
            ])

    tbl = Table(rows, colWidths=cols, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f1f5f9")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(tbl)
    doc.build(elements)
    return buf.getvalue()


def build_kas_umum_pdf(kas_data: dict, setting_info: dict, mulai: str = "", akhir: str = "") -> bytes:
    buf = io.BytesIO()
    page_w, _ = A4
    margin = 12 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm, bottomMargin=12 * mm)
    st_h = ParagraphStyle("H", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle("Sub", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_th = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white)
    st_th_r = ParagraphStyle("THR", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TD", fontName="Helvetica", fontSize=8, leading=10.5)
    st_td_r = ParagraphStyle("TDR", fontName="Helvetica-Bold", fontSize=8, leading=10.5, alignment=TA_RIGHT)

    periode_lbl = f"{_fmt_date(mulai)} - {_fmt_date(akhir)}" if mulai and akhir else "Semua Periode"
    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 4 * mm),
        Paragraph("LAPORAN REKAPITULASI KAS UMUM RT", st_h),
        Paragraph(periode_lbl, st_sub),
        Spacer(1, 4 * mm),
    ]

    sum_tbl = Table([[
        Paragraph(f"<b>Total Iuran:</b><br/>{_fmt_rp(kas_data.get('total_iuran', 0))}", st_td),
        Paragraph(f"<b>Masuk Lainnya:</b><br/>{_fmt_rp(kas_data.get('total_masuk', 0))}", st_td),
        Paragraph(f"<b>Pengeluaran:</b><br/>{_fmt_rp(kas_data.get('total_keluar', 0))}", st_td),
        Paragraph(f"<b>Saldo RKM & Iuran:</b><br/>{_fmt_rp(kas_data.get('saldo_rt', 0))}", st_td),
    ]], colWidths=[usable_w / 4] * 4)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#93c5fd")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bfdbfe")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sum_tbl)
    elements.append(Spacer(1, 4 * mm))

    items = list(reversed(kas_data.get("items") or []))
    rows = [[
        Paragraph("No", st_th),
        Paragraph("Tanggal", st_th),
        Paragraph("Kategori", st_th),
        Paragraph("Keterangan", st_th),
        Paragraph("Masuk", st_th_r),
        Paragraph("Keluar", st_th_r),
    ]]
    for idx, it in enumerate(items, start=1):
        rows.append([
            Paragraph(str(idx), st_td),
            Paragraph(_fmt_date(it.get("tgl_transaksi", "")), st_td),
            Paragraph(it.get("kategori", "") or "-", st_td),
            Paragraph(it.get("keterangan", ""), st_td),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "masuk" else "-", st_td_r),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "keluar" else "-", st_td_r),
        ])

    tbl = Table(rows, colWidths=[9 * mm, 22 * mm, 26 * mm, usable_w - 105 * mm, 24 * mm, 24 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#00529C")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(tbl)
    doc.build(elements)
    return buf.getvalue()


def build_yasinan_pdf(yasin_data: dict, setting_info: dict, mulai: str = "", akhir: str = "") -> bytes:
    buf = io.BytesIO()
    page_w, _ = A4
    margin = 12 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm, bottomMargin=12 * mm)
    st_h = ParagraphStyle("H", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle("Sub", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_th = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white)
    st_th_r = ParagraphStyle("THR", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TD", fontName="Helvetica", fontSize=8.5, leading=11)
    st_td_r = ParagraphStyle("TDR", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_RIGHT)

    periode_lbl = f"{_fmt_date(mulai)} - {_fmt_date(akhir)}" if mulai and akhir else "Semua Periode"
    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 4 * mm),
        Paragraph("LAPORAN REKAPITULASI KAS YASINAN", st_h),
        Paragraph(periode_lbl, st_sub),
        Spacer(1, 4 * mm),
    ]

    sum_tbl = Table([[
        Paragraph(f"<b>Total Masuk:</b> {_fmt_rp(yasin_data.get('total_masuk', 0))}", st_td),
        Paragraph(f"<b>Total Keluar:</b> {_fmt_rp(yasin_data.get('total_keluar', 0))}", st_td),
        Paragraph(f"<b>Saldo Akhir:</b> {_fmt_rp(yasin_data.get('saldo', 0))}", st_td),
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ecfdf5")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#6ee7b7")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sum_tbl)
    elements.append(Spacer(1, 4 * mm))

    items = list(reversed(yasin_data.get("items") or []))
    rows = [[
        Paragraph("No", st_th),
        Paragraph("Tanggal", st_th),
        Paragraph("Keterangan", st_th),
        Paragraph("Masuk", st_th_r),
        Paragraph("Keluar", st_th_r),
    ]]
    for idx, it in enumerate(items, start=1):
        rows.append([
            Paragraph(str(idx), st_td),
            Paragraph(_fmt_date(it.get("tgl_transaksi", "")), st_td),
            Paragraph(it.get("keterangan", ""), st_td),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "masuk" else "-", st_td_r),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "keluar" else "-", st_td_r),
        ])

    tbl = Table(rows, colWidths=[10 * mm, 24 * mm, usable_w - 86 * mm, 26 * mm, 26 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#065f46")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(tbl)
    doc.build(elements)
    return buf.getvalue()


def build_kas_umum_pdf(kas_data: dict, setting_info: dict, mulai: str = "", akhir: str = "") -> bytes:
    buf = io.BytesIO()
    page_w, _ = A4
    margin = 12 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=12 * mm, bottomMargin=12 * mm)
    st_h = ParagraphStyle("H", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle("Sub", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_th = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white)
    st_th_r = ParagraphStyle("THR", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TD", fontName="Helvetica", fontSize=8, leading=10.5)
    st_td_r = ParagraphStyle("TDR", fontName="Helvetica-Bold", fontSize=8, leading=10.5, alignment=TA_RIGHT)

    periode_lbl = f"{_fmt_date(mulai)} - {_fmt_date(akhir)}" if mulai and akhir else "Semua Periode"
    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 4 * mm),
        Paragraph("LAPORAN REKAPITULASI KAS UMUM RT", st_h),
        Paragraph(periode_lbl, st_sub),
        Spacer(1, 4 * mm),
    ]

    sum_tbl = Table([[
        Paragraph(f"<b>Total Iuran:</b><br/>{_fmt_rp(kas_data.get('total_iuran', 0))}", st_td),
        Paragraph(f"<b>Masuk Lainnya:</b><br/>{_fmt_rp(kas_data.get('total_masuk', 0))}", st_td),
        Paragraph(f"<b>Pengeluaran:</b><br/>{_fmt_rp(kas_data.get('total_keluar', 0))}", st_td),
        Paragraph(f"<b>Saldo RKM & Iuran:</b><br/>{_fmt_rp(kas_data.get('saldo_rt', 0))}", st_td),
    ]], colWidths=[usable_w / 4] * 4)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#93c5fd")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bfdbfe")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sum_tbl)
    elements.append(Spacer(1, 4 * mm))

    items = list(reversed(kas_data.get("items") or []))
    rows = [[
        Paragraph("No", st_th),
        Paragraph("Tanggal", st_th),
        Paragraph("Kategori", st_th),
        Paragraph("Keterangan", st_th),
        Paragraph("Masuk", st_th_r),
        Paragraph("Keluar", st_th_r),
    ]]
    for idx, it in enumerate(items, start=1):
        rows.append([
            Paragraph(str(idx), st_td),
            Paragraph(_fmt_date(it.get("tgl_transaksi", "")), st_td),
            Paragraph(it.get("kategori", "") or "-", st_td),
            Paragraph(it.get("keterangan", ""), st_td),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "masuk" else "-", st_td_r),
            Paragraph(_fmt_num(it["jumlah"]) if it.get("jenis") == "keluar" else "-", st_td_r),
        ])

    tbl = Table(rows, colWidths=[9 * mm, 22 * mm, 26 * mm, usable_w - 105 * mm, 24 * mm, 24 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#00529C")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(tbl)
    doc.build(elements)
    return buf.getvalue()


def build_tunggakan_pdf(tunggakan_data: dict, setting_info: dict, search: str = "") -> bytes:
    from xml.sax.saxutils import escape as xml_esc

    buf = io.BytesIO()
    page_w, _ = A4
    margin = 12 * mm
    usable_w = page_w - (2 * margin)

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
    )

    tahun = tunggakan_data.get("tahun") or datetime.now().year
    batas_bulan = int(tunggakan_data.get("batas_bulan") or 12)
    tarif = int(tunggakan_data.get("tarif") or 0)
    total_warga = int(tunggakan_data.get("total_warga") or 0)
    total_tunggakan = int(tunggakan_data.get("total_tunggakan") or 0)
    items = tunggakan_data.get("items") or []

    st_h = ParagraphStyle("TH_Title", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle(
        "TH_Sub", fontName="Helvetica", fontSize=8, leading=10.5, alignment=TA_CENTER,
        textColor=colors.HexColor("#475569"),
    )
    st_sum_lbl = ParagraphStyle("SumLbl", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_sum_val = ParagraphStyle("SumVal", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_sum_red = ParagraphStyle("SumRed", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_th = ParagraphStyle("TG_TH", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_LEFT)
    st_th_c = ParagraphStyle("TG_THC", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_CENTER)
    st_th_r = ParagraphStyle("TG_THR", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_RIGHT)
    st_td = ParagraphStyle("TG_TD", fontName="Helvetica", fontSize=7.8, leading=10, alignment=TA_LEFT)
    st_td_b = ParagraphStyle("TG_TDB", fontName="Helvetica-Bold", fontSize=7.8, leading=10, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("TG_TDC", fontName="Helvetica", fontSize=7.8, leading=10, alignment=TA_CENTER)
    st_td_r = ParagraphStyle("TG_TDR", fontName="Helvetica-Bold", fontSize=7.8, leading=10, alignment=TA_RIGHT)
    st_tot_l = ParagraphStyle("TG_TotL", fontName="Helvetica-Bold", fontSize=8.2, leading=10.5, alignment=TA_RIGHT, textColor=colors.HexColor("#0f172a"))
    st_tot_c = ParagraphStyle("TG_TotC", fontName="Helvetica-Bold", fontSize=8.2, leading=10.5, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_tot_r = ParagraphStyle("TG_TotR", fontName="Helvetica-Bold", fontSize=8.2, leading=10.5, alignment=TA_RIGHT, textColor=colors.HexColor("#be123c"))
    st_empty = ParagraphStyle("TG_Empty", fontName="Helvetica-Bold", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#059669"))
    st_sign = ParagraphStyle("TG_Sign", fontName="Helvetica", fontSize=8.2, leading=11, alignment=TA_CENTER)
    st_sign_name = ParagraphStyle("TG_SignName", fontName="Helvetica-Bold", fontSize=8.2, leading=11, alignment=TA_CENTER)

    printed_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    batas_lbl = BULAN_SHORT[batas_bulan] if 1 <= batas_bulan <= 12 else str(batas_bulan)
    sub_parts = [f"Periode s.d. {batas_lbl} {tahun}", f"Dicetak: {printed_str}"]
    if search and search.strip():
        sub_parts.append(f"Filter: \"{xml_esc(search.strip())}\"")

    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 3.5 * mm),
        Paragraph(f"LAPORAN TUNGGAKAN IURAN WARGA TAHUN {tahun}", st_h),
        Paragraph(" &bull; ".join(sub_parts), st_sub),
        Spacer(1, 3.5 * mm),
    ]

    sum_tbl = Table([[
        [Paragraph("WARGA MENUNGGAK", st_sum_lbl), Paragraph(f"{_fmt_num(total_warga)} Warga", st_sum_val)],
        [Paragraph("TARIF / BULAN", st_sum_lbl), Paragraph(_fmt_rp(tarif), st_sum_val)],
        [Paragraph("TOTAL TUNGGAKAN", st_sum_lbl), Paragraph(_fmt_rp(total_tunggakan), st_sum_red)],
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (1, 0), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#fff1f2")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#cbd5e1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(sum_tbl)
    elements.append(Spacer(1, 4 * mm))

    col_widths = [10 * mm, 13 * mm, 44 * mm, usable_w - 109 * mm, 12 * mm, 30 * mm]
    rows = [[
        Paragraph("No", st_th_c),
        Paragraph("ID", st_th_c),
        Paragraph("Nama Warga", st_th),
        Paragraph("Bulan Belum Bayar", st_th),
        Paragraph("Bln", st_th_c),
        Paragraph("Nominal (Rp)", st_th_r),
    ]]

    total_bln = 0
    if items:
        for idx, it in enumerate(items, start=1):
            bln_list = it.get("bulan_belum") or []
            bln_str = ", ".join(BULAN_SHORT[b] for b in bln_list if 1 <= int(b) <= 12)
            jml_bln = int(it.get("jumlah_belum") or len(bln_list))
            total_bln += jml_bln
            rows.append([
                Paragraph(str(idx), st_td_c),
                Paragraph(str(it.get("id_warga", "-")), st_td_c),
                Paragraph(xml_esc(str(it.get("nama") or "-")), st_td_b),
                Paragraph(bln_str or "-", st_td),
                Paragraph(str(jml_bln), st_td_c),
                Paragraph(_fmt_num(it.get("nominal_tunggakan", 0)), st_td_r),
            ])
    else:
        rows.append([
            Paragraph("Semua warga aktif sudah lunas untuk periode ini.", st_empty),
            "", "", "", "", "",
        ])

    # Baris total
    rows.append([
        Paragraph("TOTAL TUNGGAKAN", st_tot_l),
        "", "", "",
        Paragraph(_fmt_num(total_bln), st_tot_c),
        Paragraph(_fmt_num(total_tunggakan), st_tot_r),
    ])

    last_row = len(rows) - 1
    tbl_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#be123c")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#64748b")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("SPAN", (0, last_row), (3, last_row)),
        ("BACKGROUND", (0, last_row), (-1, last_row), colors.HexColor("#f1f5f9")),
        ("LINEABOVE", (0, last_row), (-1, last_row), 1.0, colors.HexColor("#475569")),
    ]
    if items:
        for r in range(1, last_row):
            if r % 2 == 0:
                tbl_styles.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f8fafc")))
    else:
        tbl_styles.append(("SPAN", (0, 1), (5, 1)))
        tbl_styles.append(("TOPPADDING", (0, 1), (5, 1), 10))
        tbl_styles.append(("BOTTOMPADDING", (0, 1), (5, 1), 10))

    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle(tbl_styles))
    elements.append(tbl)
    elements.append(Spacer(1, 8 * mm))

    ketua = xml_esc(str(setting_info.get("ketua") or "").strip())
    bendahara = xml_esc(str(setting_info.get("bendahara") or "").strip())
    tgl_cetak_sign = datetime.now().strftime("%d %B %Y")
    # Ubah nama bulan Inggris ke Indonesia
    for en, idn in [
        ("January", "Januari"), ("February", "Februari"), ("March", "Maret"),
        ("April", "April"), ("May", "Mei"), ("June", "Juni"),
        ("July", "Juli"), ("August", "Agustus"), ("September", "September"),
        ("October", "Oktober"), ("November", "November"), ("December", "Desember"),
    ]:
        tgl_cetak_sign = tgl_cetak_sign.replace(en, idn)

    sign_tbl = Table([
        [
            Paragraph("Mengetahui,<br/>Ketua", st_sign),
            Paragraph(f"{tgl_cetak_sign}<br/>Bendahara Keuangan", st_sign),
        ],
        ["", ""],
        [
            Paragraph(f"<u><b>{ketua}</b></u>" if ketua else "( ____________________ )", st_sign_name),
            Paragraph(f"<u><b>{bendahara}</b></u>" if bendahara else "( ____________________ )", st_sign_name),
        ],
    ], colWidths=[usable_w / 2, usable_w / 2], rowHeights=[None, 16 * mm, None])
    sign_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(sign_tbl)

    doc.build(elements)
    return buf.getvalue()

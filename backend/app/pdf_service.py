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
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from reportlab.pdfgen import canvas as pdf_canvas
from xml.sax.saxutils import escape as xml_esc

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


def _qr_drawing(data_str: str, size_mm: float = 10.5) -> Drawing:
    size_pt = size_mm * mm
    widget = qr.QrCodeWidget(str(data_str or "-"), barLevel="M")
    bounds = widget.getBounds()
    w = max(1.0, bounds[2] - bounds[0])
    h = max(1.0, bounds[3] - bounds[1])
    d = Drawing(size_pt, size_pt, transform=[size_pt / w, 0, 0, size_pt / h, 0, 0])
    d.add(widget)
    return d


def build_daftar_pembayaran_pdf(data: dict) -> bytes:
    buf = io.BytesIO()
    page_w, page_h = landscape(A4)
    margin_lr = 8 * mm
    margin_top = 16 * mm
    margin_bottom = 6 * mm
    usable_w = page_w - (2 * margin_lr)

    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=margin_top,
        bottomMargin=margin_bottom,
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
    w_no = 6.5 * mm
    w_id = 8.5 * mm
    w_nama = 43 * mm
    w_tot = 15.5 * mm
    w_sisa = 15.5 * mm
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
            nama_qr_tbl = Table(
                [[
                    Paragraph(xml_esc(str(w["nama"]).upper()), st_cell_b),
                    _qr_drawing(str(w["id"]), size_mm=10.5),
                ]],
                colWidths=[30.5 * mm, 11.5 * mm],
            )
            nama_qr_tbl.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            row_cells = [
                Paragraph(str(no), st_cell_c),
                Paragraph(f"<b>{w['id']}</b>", st_cell_c),
                nama_qr_tbl,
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


def build_warga_pdf(items: list[dict], setting_info: dict, status_filter: str = "all", search: str = "") -> bytes:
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

    total_warga = len(items)
    total_aktif = sum(1 for w in items if (w.get("status") or "").lower() == "aktif")
    total_nonaktif = total_warga - total_aktif

    st_h = ParagraphStyle("WG_Title", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle(
        "WG_Sub", fontName="Helvetica", fontSize=8, leading=10.5, alignment=TA_CENTER,
        textColor=colors.HexColor("#475569"),
    )
    st_sum_lbl = ParagraphStyle("WG_SumLbl", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_sum_val = ParagraphStyle("WG_SumVal", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_sum_ok = ParagraphStyle("WG_SumOk", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_sum_red = ParagraphStyle("WG_SumRed", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_th = ParagraphStyle("WG_TH", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_LEFT)
    st_th_c = ParagraphStyle("WG_THC", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_CENTER)
    st_td = ParagraphStyle("WG_TD", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_b = ParagraphStyle("WG_TDB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("WG_TDC", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_td_cb = ParagraphStyle("WG_TDCB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_st_ok = ParagraphStyle("WG_StOk", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_st_red = ParagraphStyle("WG_StRed", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_empty = ParagraphStyle("WG_Empty", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#64748b"))
    st_sign = ParagraphStyle("WG_Sign", fontName="Helvetica", fontSize=8.2, leading=11, alignment=TA_CENTER)
    st_sign_name = ParagraphStyle("WG_SignName", fontName="Helvetica-Bold", fontSize=8.2, leading=11, alignment=TA_CENTER)

    status_label_map = {
        "aktif": "Status: Aktif",
        "tidak aktif": "Status: Tidak Aktif",
        "all": "Semua Status",
    }
    printed_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    sub_parts = [status_label_map.get((status_filter or "all").lower(), "Semua Status"), f"Dicetak: {printed_str}"]
    if search and search.strip():
        sub_parts.append(f"Filter: \"{xml_esc(search.strip())}\"")

    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 3.5 * mm),
        Paragraph("LAPORAN DATA WARGA", st_h),
        Paragraph(" &bull; ".join(sub_parts), st_sub),
        Spacer(1, 3.5 * mm),
    ]

    sum_tbl = Table([[
        [Paragraph("TOTAL WARGA", st_sum_lbl), Paragraph(f"{_fmt_num(total_warga)} Warga", st_sum_val)],
        [Paragraph("WARGA AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_aktif)} Warga", st_sum_ok)],
        [Paragraph("TIDAK AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_nonaktif)} Warga", st_sum_red)],
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#ecfdf5")),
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

    col_widths = [10 * mm, 13 * mm, 48 * mm, usable_w - 129 * mm, 34 * mm, 24 * mm]
    rows = [[
        Paragraph("No", st_th_c),
        Paragraph("ID", st_th_c),
        Paragraph("Nama Lengkap", st_th),
        Paragraph("Alamat", st_th),
        Paragraph("Nomor WA", st_th_c),
        Paragraph("Status", st_th_c),
    ]]

    if items:
        for idx, w in enumerate(items, start=1):
            st_raw = (w.get("status") or "aktif").strip().lower()
            is_aktif = st_raw == "aktif"
            rows.append([
                Paragraph(str(idx), st_td_c),
                Paragraph(str(w.get("id", "-")), st_td_cb),
                Paragraph(xml_esc(str(w.get("nama") or "-").upper()), st_td_b),
                Paragraph(xml_esc(str(w.get("alamat") or "-")), st_td),
                Paragraph(xml_esc(str(w.get("no_hp") or "-")), st_td_c),
                Paragraph("AKTIF" if is_aktif else "TIDAK AKTIF", st_st_ok if is_aktif else st_st_red),
            ])
    else:
        rows.append([
            Paragraph("Tidak ada data warga sesuai filter.", st_empty),
            "", "", "", "", "",
        ])

    tbl_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#00529C")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#64748b")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if items:
        for r in range(1, len(rows)):
            if (items[r - 1].get("status") or "aktif").lower() != "aktif":
                tbl_styles.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fff1f2")))
            elif r % 2 == 0:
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


def build_warga_pdf(items: list[dict], setting_info: dict, status_filter: str = "all", search: str = "") -> bytes:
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

    total_warga = len(items)
    total_aktif = sum(1 for w in items if (w.get("status") or "").lower() == "aktif")
    total_nonaktif = total_warga - total_aktif

    st_h = ParagraphStyle("WG_Title", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle(
        "WG_Sub", fontName="Helvetica", fontSize=8, leading=10.5, alignment=TA_CENTER,
        textColor=colors.HexColor("#475569"),
    )
    st_sum_lbl = ParagraphStyle("WG_SumLbl", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_sum_val = ParagraphStyle("WG_SumVal", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_sum_ok = ParagraphStyle("WG_SumOk", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_sum_red = ParagraphStyle("WG_SumRed", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_th = ParagraphStyle("WG_TH", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_LEFT)
    st_th_c = ParagraphStyle("WG_THC", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_CENTER)
    st_td = ParagraphStyle("WG_TD", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_b = ParagraphStyle("WG_TDB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("WG_TDC", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_td_cb = ParagraphStyle("WG_TDCB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_st_ok = ParagraphStyle("WG_StOk", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_st_red = ParagraphStyle("WG_StRed", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_empty = ParagraphStyle("WG_Empty", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#64748b"))
    st_sign = ParagraphStyle("WG_Sign", fontName="Helvetica", fontSize=8.2, leading=11, alignment=TA_CENTER)
    st_sign_name = ParagraphStyle("WG_SignName", fontName="Helvetica-Bold", fontSize=8.2, leading=11, alignment=TA_CENTER)

    status_label_map = {
        "aktif": "Status: Aktif",
        "tidak aktif": "Status: Tidak Aktif",
        "all": "Semua Status",
    }
    printed_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    sub_parts = [status_label_map.get((status_filter or "all").lower(), "Semua Status"), f"Dicetak: {printed_str}"]
    if search and search.strip():
        sub_parts.append(f"Filter: \"{xml_esc(search.strip())}\"")

    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 3.5 * mm),
        Paragraph("LAPORAN DATA WARGA", st_h),
        Paragraph(" &bull; ".join(sub_parts), st_sub),
        Spacer(1, 3.5 * mm),
    ]

    sum_tbl = Table([[
        [Paragraph("TOTAL WARGA", st_sum_lbl), Paragraph(f"{_fmt_num(total_warga)} Warga", st_sum_val)],
        [Paragraph("WARGA AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_aktif)} Warga", st_sum_ok)],
        [Paragraph("TIDAK AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_nonaktif)} Warga", st_sum_red)],
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#ecfdf5")),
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

    col_widths = [10 * mm, 13 * mm, 48 * mm, usable_w - 129 * mm, 34 * mm, 24 * mm]
    rows = [[
        Paragraph("No", st_th_c),
        Paragraph("ID", st_th_c),
        Paragraph("Nama Lengkap", st_th),
        Paragraph("Alamat", st_th),
        Paragraph("Nomor WA", st_th_c),
        Paragraph("Status", st_th_c),
    ]]

    if items:
        for idx, w in enumerate(items, start=1):
            st_raw = (w.get("status") or "aktif").strip().lower()
            is_aktif = st_raw == "aktif"
            rows.append([
                Paragraph(str(idx), st_td_c),
                Paragraph(str(w.get("id", "-")), st_td_cb),
                Paragraph(xml_esc(str(w.get("nama") or "-").upper()), st_td_b),
                Paragraph(xml_esc(str(w.get("alamat") or "-")), st_td),
                Paragraph(xml_esc(str(w.get("no_hp") or "-")), st_td_c),
                Paragraph("AKTIF" if is_aktif else "TIDAK AKTIF", st_st_ok if is_aktif else st_st_red),
            ])
    else:
        rows.append([
            Paragraph("Tidak ada data warga sesuai filter.", st_empty),
            "", "", "", "", "",
        ])

    tbl_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#00529C")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#64748b")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if items:
        for r in range(1, len(rows)):
            if (items[r - 1].get("status") or "aktif").lower() != "aktif":
                tbl_styles.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fff1f2")))
            elif r % 2 == 0:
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


def build_warga_pdf(items: list[dict], setting_info: dict, status_filter: str = "all", search: str = "") -> bytes:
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

    total_warga = len(items)
    total_aktif = sum(1 for w in items if (w.get("status") or "").lower() == "aktif")
    total_nonaktif = total_warga - total_aktif

    st_h = ParagraphStyle("WG_Title", fontName="Helvetica-Bold", fontSize=11, leading=14, alignment=TA_CENTER)
    st_sub = ParagraphStyle(
        "WG_Sub", fontName="Helvetica", fontSize=8, leading=10.5, alignment=TA_CENTER,
        textColor=colors.HexColor("#475569"),
    )
    st_sum_lbl = ParagraphStyle("WG_SumLbl", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    st_sum_val = ParagraphStyle("WG_SumVal", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    st_sum_ok = ParagraphStyle("WG_SumOk", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_sum_red = ParagraphStyle("WG_SumRed", fontName="Helvetica-Bold", fontSize=10, leading=12.5, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_th = ParagraphStyle("WG_TH", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_LEFT)
    st_th_c = ParagraphStyle("WG_THC", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, textColor=colors.white, alignment=TA_CENTER)
    st_td = ParagraphStyle("WG_TD", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_b = ParagraphStyle("WG_TDB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("WG_TDC", fontName="Helvetica", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_td_cb = ParagraphStyle("WG_TDCB", fontName="Helvetica-Bold", fontSize=7.6, leading=9.8, alignment=TA_CENTER)
    st_st_ok = ParagraphStyle("WG_StOk", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#047857"))
    st_st_red = ParagraphStyle("WG_StRed", fontName="Helvetica-Bold", fontSize=7.2, leading=9, alignment=TA_CENTER, textColor=colors.HexColor("#be123c"))
    st_empty = ParagraphStyle("WG_Empty", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#64748b"))
    st_sign = ParagraphStyle("WG_Sign", fontName="Helvetica", fontSize=8.2, leading=11, alignment=TA_CENTER)
    st_sign_name = ParagraphStyle("WG_SignName", fontName="Helvetica-Bold", fontSize=8.2, leading=11, alignment=TA_CENTER)

    status_label_map = {
        "aktif": "Status: Aktif",
        "tidak aktif": "Status: Tidak Aktif",
        "all": "Semua Status",
    }
    printed_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    sub_parts = [status_label_map.get((status_filter or "all").lower(), "Semua Status"), f"Dicetak: {printed_str}"]
    if search and search.strip():
        sub_parts.append(f"Filter: \"{xml_esc(search.strip())}\"")

    elements = [
        _kop_surat(setting_info, usable_w),
        Spacer(1, 3.5 * mm),
        Paragraph("LAPORAN DATA WARGA", st_h),
        Paragraph(" &bull; ".join(sub_parts), st_sub),
        Spacer(1, 3.5 * mm),
    ]

    sum_tbl = Table([[
        [Paragraph("TOTAL WARGA", st_sum_lbl), Paragraph(f"{_fmt_num(total_warga)} Warga", st_sum_val)],
        [Paragraph("WARGA AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_aktif)} Warga", st_sum_ok)],
        [Paragraph("TIDAK AKTIF", st_sum_lbl), Paragraph(f"{_fmt_num(total_nonaktif)} Warga", st_sum_red)],
    ]], colWidths=[usable_w / 3] * 3)
    sum_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#ecfdf5")),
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

    col_widths = [10 * mm, 13 * mm, 48 * mm, usable_w - 129 * mm, 34 * mm, 24 * mm]
    rows = [[
        Paragraph("No", st_th_c),
        Paragraph("ID", st_th_c),
        Paragraph("Nama Lengkap", st_th),
        Paragraph("Alamat", st_th),
        Paragraph("Nomor WA", st_th_c),
        Paragraph("Status", st_th_c),
    ]]

    if items:
        for idx, w in enumerate(items, start=1):
            st_raw = (w.get("status") or "aktif").strip().lower()
            is_aktif = st_raw == "aktif"
            rows.append([
                Paragraph(str(idx), st_td_c),
                Paragraph(str(w.get("id", "-")), st_td_cb),
                Paragraph(xml_esc(str(w.get("nama") or "-").upper()), st_td_b),
                Paragraph(xml_esc(str(w.get("alamat") or "-")), st_td),
                Paragraph(xml_esc(str(w.get("no_hp") or "-")), st_td_c),
                Paragraph("AKTIF" if is_aktif else "TIDAK AKTIF", st_st_ok if is_aktif else st_st_red),
            ])
    else:
        rows.append([
            Paragraph("Tidak ada data warga sesuai filter.", st_empty),
            "", "", "", "", "",
        ])

    tbl_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#00529C")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#64748b")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if items:
        for r in range(1, len(rows)):
            if (items[r - 1].get("status") or "aktif").lower() != "aktif":
                tbl_styles.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fff1f2")))
            elif r % 2 == 0:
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



def build_kartu_warga_pdf(
    items: list[dict],
    setting_info: dict,
    tahun: int,
    biaya_per_bulan: int = 10000,
) -> bytes:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    buf = io.BytesIO()
    page_w, page_h = 215 * mm, 330 * mm
    card_w, card_h = 107.5 * mm, 165 * mm
    pad = 10 * mm
    inner_w = card_w - 2 * pad  # 87.5mm

    c = pdf_canvas.Canvas(buf, pagesize=(page_w, page_h))

    nama_org = str(setting_info.get("nama_organisasi") or "RKM & IURAN RT.06").upper()
    link_cek = str(setting_info.get("link_cek") or "https://sirkm.arscomcopy.com/cek").strip().lower()
    nama_ketua = str(setting_info.get("ketua") or "WINARDI").strip().upper()
    nominal_lbl = f"Rp {_fmt_num(biaya_per_bulan)} / Bln"

    logo_filename = setting_info.get("logo") or ""
    logo_path = (DATA_DIR / "uploads" / logo_filename) if logo_filename else None
    has_logo = bool(logo_path and logo_path.is_file())
    ttd_path = DATA_DIR / "uploads" / "ttd_rt.jpg"
    has_ttd = ttd_path.is_file()

    months = [
        "Januari", "Februari", "Maret", "April", "Mei", "Juni",
        "Juli", "Agustus", "September", "Oktober", "November", "Desember",
    ]

    def _fit_text(text: str, font_name: str, font_size: float, max_w: float) -> str:
        s = str(text or "")
        if stringWidth(s, font_name, font_size) <= max_w:
            return s
        ell = "..."
        while s and stringWidth(s + ell, font_name, font_size) > max_w:
            s = s[:-1]
        return s + ell

    def _wrap_text(text: str, font_name: str, font_size: float, max_w: float) -> list[str]:
        s = str(text or "").strip()
        if not s:
            return []
        lines: list[str] = []
        cur = ""
        for ch in s:
            if stringWidth(cur + ch, font_name, font_size) <= max_w:
                cur += ch
            else:
                if cur:
                    lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
        return lines

    def _draw_crop_marks() -> None:
        c.saveState()
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.4 * mm)
        cx, cy = page_w / 2, page_h / 2
        # Pinggir atas & bawah
        c.line(cx, page_h, cx, page_h - 7 * mm)
        c.line(cx, 0, cx, 7 * mm)
        # Pinggir kiri & kanan
        c.line(0, cy, 7 * mm, cy)
        c.line(page_w, cy, page_w - 7 * mm, cy)
        # Tengah (+)
        c.line(cx, cy - 7 * mm, cx, cy + 7 * mm)
        c.line(cx - 7 * mm, cy, cx + 7 * mm, cy)
        c.restoreState()

    chunks = [items[i:i + 4] for i in range(0, len(items), 4)] or [[]]
    for p_idx, page_items in enumerate(chunks):
        for slot_idx, w in enumerate(page_items):
            col = slot_idx % 2
            row = slot_idx // 2  # 0 = atas, 1 = bawah
            ox = col * card_w
            oy = page_h - (row + 1) * card_h  # origin kiri-bawah kartu
            x0 = ox + pad
            y_top = oy + card_h - pad

            # --- Kop Kartu ---
            text_x = x0
            if has_logo:
                try:
                    c.drawImage(
                        str(logo_path),
                        x0,
                        y_top - 12 * mm,
                        width=12 * mm,
                        height=12 * mm,
                        preserveAspectRatio=True,
                        anchor="c",
                        mask="auto",
                    )
                    text_x = x0 + 14.5 * mm
                except Exception:
                    text_x = x0

            kop_max_w = (x0 + inner_w) - text_x
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 12)
            c.drawString(text_x, y_top - 4 * mm, "KARTU IURAN")
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(text_x, y_top - 7.8 * mm, _fit_text(nama_org, "Helvetica-Bold", 8.5, kop_max_w))
            c.setFont("Helvetica-Bold", 8)
            c.drawString(text_x, y_top - 11.2 * mm, f"TAHUN {tahun}")

            line_y = y_top - 13.5 * mm
            c.setStrokeColor(colors.black)
            c.setLineWidth(1.6)
            c.line(x0, line_y, x0 + inner_w, line_y)

            # --- Biodata + QR ID Warga ---
            bio_top = line_y - 3 * mm
            qr_box_size = 15 * mm
            qr_x = x0 + inner_w - qr_box_size
            qr_y = bio_top - qr_box_size

            c.setLineWidth(1.3)
            c.rect(qr_x, qr_y, qr_box_size, qr_box_size, stroke=1, fill=0)
            try:
                q_draw = _qr_drawing(str(w.get("id", "-")), size_mm=13.5)
                renderPDF.draw(q_draw, c, qr_x + 0.75 * mm, qr_y + 0.75 * mm)
            except Exception:
                pass

            label_w = 17.5 * mm
            sep_x = x0 + label_w
            val_x = sep_x + 3 * mm
            val_max_w = (qr_x - 2.5 * mm) - val_x

            bio_rows = [
                ("NAMA", str(w.get("nama") or "-").upper()),
                ("ID/NO.HP", f"{w.get('id', '-')} / {w.get('no_hp') or '-'}"),
                ("IURAN", nominal_lbl),
            ]
            for bi, (lbl, val) in enumerate(bio_rows):
                by = bio_top - 4.2 * mm - bi * 4.4 * mm
                c.setFont("Helvetica", 7.3)
                c.drawString(x0, by, lbl)
                c.drawString(sep_x, by, ":")
                c.setFont("Helvetica-Bold", 7.3)
                c.drawString(val_x, by, _fit_text(val, "Helvetica-Bold", 7.3, val_max_w))

            # --- Tabel 12 Bulan ---
            tbl_top = qr_y - 3 * mm
            hdr_h = 6.5 * mm
            row_h = 6.4 * mm
            tbl_h = hdr_h + 12 * row_h
            tbl_bottom = tbl_top - tbl_h
            col_ws = [8 * mm, 21.5 * mm, 19 * mm, 21 * mm, 18 * mm]  # sum = 87.5mm
            headers = ["NO", "BULAN", "TGL BAYAR", "NOMINAL", "PARAF"]

            # Background header abu muda
            c.setFillColor(colors.HexColor("#f3f4f6"))
            c.rect(x0, tbl_top - hdr_h, inner_w, hdr_h, stroke=0, fill=1)
            c.setFillColor(colors.black)

            # Teks header
            cx_col = x0
            c.setFont("Helvetica-Bold", 6.5)
            for cw, htxt in zip(col_ws, headers):
                c.drawCentredString(cx_col + cw / 2, tbl_top - hdr_h + 2.2 * mm, htxt)
                cx_col += cw

            # Baris bulan
            for mi, bln_name in enumerate(months):
                ry = tbl_top - hdr_h - (mi + 1) * row_h
                c.setFont("Helvetica", 7.2)
                c.drawCentredString(x0 + col_ws[0] / 2, ry + 2.1 * mm, str(mi + 1))
                c.setFont("Helvetica-Bold", 7.2)
                c.drawString(x0 + col_ws[0] + 1.8 * mm, ry + 2.1 * mm, bln_name)

            # Garis dalam tabel
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.8)
            cx_col = x0
            for cw in col_ws[:-1]:
                cx_col += cw
                c.line(cx_col, tbl_bottom, cx_col, tbl_top)
            for mi in range(1, 12):
                ry = tbl_top - hdr_h - mi * row_h
                c.line(x0, ry, x0 + inner_w, ry)

            # Garis bawah header tebal
            c.setLineWidth(1.8)
            c.line(x0, tbl_top - hdr_h, x0 + inner_w, tbl_top - hdr_h)
            # Border luar tabel tebal
            c.setLineWidth(1.6)
            c.rect(x0, tbl_bottom, inner_w, tbl_h, stroke=1, fill=0)

            # --- Footer Kartu ---
            foot_bottom = oy + pad
            note_w = 51 * mm
            ttd_center_x = x0 + note_w + (inner_w - note_w) / 2

            # Kiri: Catatan + Link Cek
            c.setFont("Helvetica-Bold", 6.5)
            c.drawString(x0, foot_bottom + 15.5 * mm, "CATATAN:")
            cat_w = stringWidth("CATATAN:", "Helvetica-Bold", 6.5)
            c.setLineWidth(0.5)
            c.line(x0, foot_bottom + 14.9 * mm, x0 + cat_w, foot_bottom + 14.9 * mm)

            c.setFont("Helvetica", 6.2)
            c.drawString(x0, foot_bottom + 11.8 * mm, "- Pembayaran di tarik sebelum Tgl 10 tiap bln")
            c.drawString(x0, foot_bottom + 8.6 * mm, "- Total pembayaran bisa di cek di link:")

            c.setFont("Helvetica-BoldOblique", 6.1)
            link_lines = _wrap_text(link_cek, "Helvetica-BoldOblique", 6.1, note_w)
            for li, ltxt in enumerate(link_lines[:3]):
                c.drawString(x0, foot_bottom + 5.2 * mm - li * 2.8 * mm, ltxt)

            # Kanan: Tanda tangan Ketua RT.06
            c.setFont("Helvetica", 7)
            c.drawCentredString(ttd_center_x, foot_bottom + 15.5 * mm, "Ketua RT.06")
            if has_ttd:
                try:
                    c.drawImage(
                        str(ttd_path),
                        ttd_center_x - 10 * mm,
                        foot_bottom + 3.2 * mm,
                        width=20 * mm,
                        height=11.5 * mm,
                        preserveAspectRatio=True,
                        anchor="c",
                        mask="auto",
                    )
                except Exception:
                    pass
            c.setFont("Helvetica-Bold", 7)
            ketua_lbl = _fit_text(nama_ketua, "Helvetica-Bold", 7, inner_w - note_w)
            c.drawCentredString(ttd_center_x, foot_bottom + 0.5 * mm, ketua_lbl)
            kw = stringWidth(ketua_lbl, "Helvetica-Bold", 7)
            c.setLineWidth(0.6)
            c.line(ttd_center_x - kw / 2, foot_bottom - 0.1 * mm, ttd_center_x + kw / 2, foot_bottom - 0.1 * mm)

        _draw_crop_marks()
        if p_idx + 1 < len(chunks):
            c.showPage()

    c.save()
    return buf.getvalue()


def build_rekap_setoran_pdf(data: dict, paper_width: int = 58) -> bytes:
    """Bangun PDF Rekap Setoran format termal 58mm atau 80mm dengan Kop + Logo & Barcode Total Setor."""
    from reportlab.pdfgen import canvas as pdf_canvas
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.graphics.barcode import code128

    is_80 = int(paper_width or 58) == 80
    page_w = (80 if is_80 else 58) * mm
    margin_x = (3.0 if is_80 else 2.2) * mm
    margin_y = (3.5 if is_80 else 2.8) * mm
    inner_w = page_w - 2 * margin_x

    # Font sizes scaled for 58mm vs 80mm
    fs_org = 9.5 if is_80 else 8.0
    fs_addr = 7.0 if is_80 else 6.0
    fs_title = 10.5 if is_80 else 8.8
    fs_sub = 8.5 if is_80 else 7.2
    fs_meta = 7.8 if is_80 else 6.6
    fs_th = 8.0 if is_80 else 6.8
    fs_td = 8.2 if is_80 else 6.9
    fs_label_big = 11.5 if is_80 else 9.5
    fs_total_big = 16.0 if is_80 else 12.8
    fs_bc = 7.2 if is_80 else 6.2
    fs_name = 9.5 if is_80 else 8.0

    col_no = (9.0 if is_80 else 6.8) * mm
    col_jml = (25.0 if is_80 else 19.5) * mm
    col_jenis = inner_w - col_no - col_jml
    pad_x = (1.8 if is_80 else 1.3) * mm
    line_h = (3.7 if is_80 else 3.2) * mm

    def _wrap(text: str, font: str, size: float, max_w: float) -> list[str]:
        words = str(text or "").split()
        if not words:
            return [""]
        lines = []
        cur = ""
        for w in words:
            test = f"{cur} {w}".strip()
            if stringWidth(test, font, size) <= max_w:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                if stringWidth(w, font, size) > max_w:
                    chunk = ""
                    for ch in w:
                        if stringWidth(chunk + ch, font, size) <= max_w:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    cur = chunk
                else:
                    cur = w
        if cur:
            lines.append(cur)
        return lines or [""]

    s_info = data.get("settings") or {}
    org_name = (s_info.get("nama_organisasi") or "RKM & IURAN RT.06").strip().upper()
    org_addr = " ".join(str(s_info.get("alamat") or "").splitlines()).strip()
    logo_name = (s_info.get("logo") or "").strip()
    logo_path = DATA_DIR / "uploads" / logo_name if logo_name else None
    has_logo = bool(logo_path and logo_path.is_file())

    org_lines = _wrap(org_name, "Helvetica-Bold", fs_org, inner_w - 2 * pad_x)
    addr_lines = _wrap(org_addr, "Helvetica", fs_addr, inner_w - 2 * pad_x) if org_addr else []

    raw_items = data.get("items") or []
    clean_items = []
    for it in raw_items:
        lbl = str(it.get("jenis") or "").strip()
        nom = int(it.get("jumlah") or 0)
        if lbl or nom > 0:
            clean_items.append({"jenis": lbl or "RKM", "jumlah": nom})
    if not clean_items:
        clean_items.append({
            "jenis": (data.get("jenis_pembayaran") or "RKM").strip(),
            "jumlah": int(data.get("jumlah_iuran") or 0),
        })

    jumlah_iuran = int(data.get("jumlah_iuran") if data.get("jumlah_iuran") is not None else sum(i["jumlah"] for i in clean_items))
    bisaroh_label = (data.get("bisaroh_label") or "").strip()
    bisaroh_nominal = int(data.get("bisaroh_nominal") or 0)
    jumlah_setor = int(data.get("jumlah_setor") if data.get("jumlah_setor") is not None else (jumlah_iuran - bisaroh_nominal))
    nama_penyetor = (data.get("nama_penyetor") or "").strip().upper()
    generated_at = (data.get("generated_at") or "").strip()
    periode_label = (data.get("periode_label") or "").strip()
    show_bisaroh = bool(bisaroh_label or bisaroh_nominal > 0)
    barcode_value = str(max(0, jumlah_setor))

    wrapped_items = []
    for it in clean_items:
        wlines = _wrap(it["jenis"], "Helvetica", fs_td, col_jenis - 2 * pad_x)
        rh = max((7.0 if is_80 else 6.0) * mm, len(wlines) * line_h + 2.6 * mm)
        wrapped_items.append({"lines": wlines, "jumlah": it["jumlah"], "h": rh})

    bisaroh_lines = _wrap(bisaroh_label or "BISAROH", "Helvetica", fs_td, (col_no + col_jenis) - 2 * pad_x) if show_bisaroh else []

    # Pre-calculate exact heights so receipt fits cleanly on one thermal page
    logo_size = (12.0 if is_80 else 10.0) * mm
    kop_line_h = (3.8 if is_80 else 3.2) * mm
    addr_line_h = (3.0 if is_80 else 2.6) * mm
    h_kop = (
        (logo_size + 1.8 * mm if has_logo else 1.8 * mm)
        + len(org_lines) * kop_line_h
        + len(addr_lines) * addr_line_h
        + 2.4 * mm
    )
    h_title = (6.6 if is_80 else 5.6) * mm
    h_sub = (5.0 if is_80 else 4.2) * mm
    h_tgl = (4.6 if is_80 else 4.0) * mm
    h_periode = ((4.0 if is_80 else 3.4) * mm) if periode_label else 0
    h_th = (9.2 if is_80 else 8.0) * mm
    h_items_total = sum(wi["h"] for wi in wrapped_items)
    h_iuran = (6.8 if is_80 else 5.8) * mm
    h_bisaroh = max((7.2 if is_80 else 6.2) * mm, len(bisaroh_lines) * line_h + 2.6 * mm) if show_bisaroh else 0
    h_setor_hdr = (7.0 if is_80 else 6.0) * mm
    h_setor_val = (14.0 if is_80 else 11.8) * mm
    h_barcode = (15.5 if is_80 else 13.5) * mm
    h_sig_space = (15.5 if is_80 else 13.0) * mm
    h_sig_name = (9.0 if is_80 else 7.8) * mm

    box_h = (
        h_kop + h_title + h_sub + h_tgl + h_periode + 1.5 * mm
        + h_th + h_items_total + h_iuran + h_bisaroh
        + h_setor_hdr + h_setor_val + h_barcode + h_sig_space + h_sig_name
    )
    page_h = box_h + 2 * margin_y

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=(page_w, page_h))
    x0 = margin_x
    x1 = margin_x + inner_w
    y_top = page_h - margin_y
    y_bot = margin_y

    # Outer border box
    c.setStrokeColor(colors.black)
    c.setLineWidth(1.1)
    c.rect(x0, y_bot, inner_w, box_h, stroke=1, fill=0)

    y = y_top

    # Kop: Logo + Nama Organisasi + Alamat
    y_kop_cursor = y - 1.5 * mm
    if has_logo:
        try:
            c.drawImage(
                str(logo_path),
                x0 + (inner_w - logo_size) / 2,
                y_kop_cursor - logo_size,
                width=logo_size,
                height=logo_size,
                preserveAspectRatio=True,
                anchor="c",
                mask="auto",
            )
        except Exception:
            pass
        y_kop_cursor -= logo_size + 1.2 * mm

    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", fs_org)
    for ol in org_lines:
        y_kop_cursor -= kop_line_h * 0.85
        c.drawCentredString(x0 + inner_w / 2, y_kop_cursor, ol)
        y_kop_cursor -= kop_line_h * 0.15

    if addr_lines:
        c.setFont("Helvetica", fs_addr)
        for al in addr_lines:
            y_kop_cursor -= addr_line_h * 0.85
            c.drawCentredString(x0 + inner_w / 2, y_kop_cursor, al)
            y_kop_cursor -= addr_line_h * 0.15

    y -= h_kop
    c.setLineWidth(0.9)
    c.line(x0, y, x1, y)

    # Title: LAPORAN PEMBAYARAN
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", fs_title)
    c.drawCentredString(x0 + inner_w / 2, y - h_title * 0.65, "LAPORAN PEMBAYARAN")
    y -= h_title

    # Double horizontal line under title
    c.setLineWidth(0.8)
    c.line(x0, y, x1, y)
    c.line(x0, y - 0.8 * mm, x1, y - 0.8 * mm)
    y -= 1.5 * mm

    # Subtitle: REKAP SETORAN
    c.setFont("Helvetica-Bold", fs_sub)
    c.drawString(x0 + pad_x, y - h_sub * 0.68, "REKAP SETORAN")
    y -= h_sub

    # Date line: Tgl : dd/mm/yyyy HH:mm
    c.setFont("Helvetica", fs_meta)
    c.drawRightString(x1 - pad_x, y - h_tgl * 0.65, f"Tgl : {generated_at}")
    y -= h_tgl

    if periode_label:
        c.setFont("Helvetica", fs_meta - 0.4)
        c.drawRightString(x1 - pad_x, y - h_periode * 0.62, f"Periode : {periode_label}")
        y -= h_periode

    # Table top border
    tbl_top = y
    c.setLineWidth(1.0)
    c.line(x0, tbl_top, x1, tbl_top)

    # Table Header
    x_col1 = x0 + col_no
    x_col2 = x0 + col_no + col_jenis
    c.setFont("Helvetica-Bold", fs_th)
    c.drawCentredString(x0 + col_no / 2, y - h_th * 0.58, "No.")
    c.drawCentredString(x_col1 + col_jenis / 2, y - h_th * 0.58, "Jenis Pembayaran")
    c.drawCentredString(x_col2 + col_jml / 2, y - h_th * 0.40, "Jumlah")
    c.drawCentredString(x_col2 + col_jml / 2, y - h_th * 0.76, "Pembayaran")
    y -= h_th
    c.setLineWidth(0.9)
    c.line(x0, y, x1, y)

    # Item Rows: 1..N | Jenis Pembayaran | Jumlah
    c.setFont("Helvetica", fs_td)
    for row_idx, wi in enumerate(wrapped_items, start=1):
        rh = wi["h"]
        wlines = wi["lines"]
        c.drawCentredString(x0 + col_no / 2, y - rh * 0.58, str(row_idx))
        text_block_h = len(wlines) * line_h
        start_y = y - (rh - text_block_h) / 2 - line_h * 0.72
        for idx_l, ln in enumerate(wlines):
            c.drawString(x_col1 + pad_x, start_y - idx_l * line_h, ln)
        c.drawRightString(x1 - pad_x, y - rh * 0.58, _fmt_num(wi["jumlah"]))
        y -= rh
        c.setLineWidth(0.8)
        c.line(x0, y, x1, y)

    # Vertical line between No. and Jenis only spans header + item rows
    c.line(x_col1, y, x_col1, tbl_top)

    # Row: Jumlah Iuran (merged col 0+1) | bold total
    c.setFont("Helvetica", fs_td + 0.3)
    c.drawString(x0 + pad_x, y - h_iuran * 0.62, "Jumlah Iuran")
    c.setFont("Helvetica-Bold", fs_td + 0.4)
    c.drawRightString(x1 - pad_x, y - h_iuran * 0.62, _fmt_num(jumlah_iuran))
    y -= h_iuran
    c.line(x0, y, x1, y)

    # Row (optional): Bisaroh
    if show_bisaroh:
        c.setFont("Helvetica", fs_td)
        b_block_h = len(bisaroh_lines) * line_h
        b_start_y = y - (h_bisaroh - b_block_h) / 2 - line_h * 0.72
        for idx_l, ln in enumerate(bisaroh_lines):
            c.drawString(x0 + pad_x, b_start_y - idx_l * line_h, ln)
        c.drawRightString(x1 - pad_x, y - h_bisaroh * 0.58, _fmt_num(bisaroh_nominal))
        y -= h_bisaroh
        c.line(x0, y, x1, y)

    # Vertical line between left area and Jumlah column spans header..bisaroh
    c.line(x_col2, y, x_col2, tbl_top)

    # JUMLAH SETOR header
    c.setFont("Helvetica-Bold", fs_label_big)
    c.drawCentredString(x0 + inner_w / 2, y - h_setor_hdr * 0.68, "JUMLAH SETOR")
    y -= h_setor_hdr
    c.setLineWidth(0.9)
    c.line(x0, y, x1, y)

    # Big Rp Jumlah Setor with double underline
    setor_str = f"Rp  {_fmt_num(jumlah_setor)}"
    c.setFont("Helvetica-Bold", fs_total_big)
    val_y = y - h_setor_val * 0.62
    c.drawCentredString(x0 + inner_w / 2, val_y, setor_str)
    sw = min(inner_w - 4 * mm, stringWidth(setor_str, "Helvetica-Bold", fs_total_big) + 3 * mm)
    ul_x0 = x0 + (inner_w - sw) / 2
    ul_x1 = ul_x0 + sw
    c.setLineWidth(0.9)
    c.line(ul_x0, val_y - 1.5 * mm, ul_x1, val_y - 1.5 * mm)
    c.line(ul_x0, val_y - 2.3 * mm, ul_x1, val_y - 2.3 * mm)
    y -= h_setor_val
    c.setLineWidth(1.0)
    c.line(x0, y, x1, y)

    # Barcode Total Setor di atas tanda tangan
    try:
        bc_h = (9.5 if is_80 else 8.2) * mm
        bc_probe = code128.Code128(barcode_value, barHeight=bc_h, barWidth=1.0, quiet=False)
        max_bc_w = inner_w - 6 * mm
        scale_bw = min(1.0, max_bc_w / max(1.0, bc_probe.width))
        bc = code128.Code128(barcode_value, barHeight=bc_h, barWidth=scale_bw, quiet=False)
        bc_x = x0 + (inner_w - bc.width) / 2
        bc_y = y - 2.0 * mm - bc_h
        bc.drawOn(c, bc_x, bc_y)
        c.setFont("Helvetica-Bold", fs_bc)
        c.drawCentredString(x0 + inner_w / 2, bc_y - 2.7 * mm, barcode_value)
    except Exception:
        pass
    y -= h_barcode

    # Signature blank space + bottom name + dashed line
    y -= h_sig_space
    if nama_penyetor:
        c.setFont("Helvetica-Bold", fs_name)
        c.drawCentredString(x0 + inner_w / 2, y - 3.2 * mm, nama_penyetor)
    dash_count = 24 if is_80 else 18
    c.setFont("Helvetica-Bold", fs_meta)
    c.drawCentredString(x0 + inner_w / 2, y - 6.8 * mm, f'"{"-" * dash_count}"')

    c.showPage()
    c.save()
    return buf.getvalue()

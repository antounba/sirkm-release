import io
from datetime import date, datetime
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import KasUmum, KasYasinan, PembayaranIuran, Setting, User, Warga

BULAN_NAMES = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
BULAN_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

# Palet warna BRImo / RKM RT.06
C_NAVY = "00386B"
C_BLUE = "00529C"
C_BLUE_LIGHT = "EFF6FF"
C_BLUE_MID = "DBEAFE"
C_ZEBRA = "F8FAFC"
C_BORDER = "CBD5E1"
C_BORDER_DARK = "334155"
C_GREEN_BG = "DCFCE7"
C_GREEN_TXT = "166534"
C_RED_BG = "FFE4E6"
C_RED_TXT = "9F1239"
C_AMBER_BG = "FEF3C7"
C_TOTAL_BG = "E2E8F0"
C_WHITE = "FFFFFF"
C_SLATE = "475569"

THIN_SIDE = Side(style="thin", color=C_BORDER)
MED_NAVY = Side(style="medium", color=C_BLUE)
DOUBLE_DARK = Side(style="double", color=C_BORDER_DARK)
TOP_DARK = Side(style="thin", color=C_BORDER_DARK)

BORDER_DATA = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
BORDER_HEADER = Border(left=THIN_SIDE, right=THIN_SIDE, top=MED_NAVY, bottom=MED_NAVY)
BORDER_TOTAL = Border(left=THIN_SIDE, right=THIN_SIDE, top=TOP_DARK, bottom=DOUBLE_DARK)
BORDER_KPI = Border(left=MED_NAVY, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)

FILL_BLUE = PatternFill("solid", fgColor=C_BLUE)
FILL_NAVY = PatternFill("solid", fgColor=C_NAVY)
FILL_BLUE_LIGHT = PatternFill("solid", fgColor=C_BLUE_LIGHT)
FILL_BLUE_MID = PatternFill("solid", fgColor=C_BLUE_MID)
FILL_ZEBRA = PatternFill("solid", fgColor=C_ZEBRA)
FILL_WHITE = PatternFill("solid", fgColor=C_WHITE)
FILL_GREEN = PatternFill("solid", fgColor=C_GREEN_BG)
FILL_RED = PatternFill("solid", fgColor=C_RED_BG)
FILL_AMBER = PatternFill("solid", fgColor=C_AMBER_BG)
FILL_TOTAL = PatternFill("solid", fgColor=C_TOTAL_BG)

FONT_BANNER = Font(name="Calibri", size=14, bold=True, color=C_WHITE)
FONT_SUBTITLE = Font(name="Calibri", size=10, italic=True, color=C_NAVY)
FONT_HEADER = Font(name="Calibri", size=10, bold=True, color=C_WHITE)
FONT_DATA = Font(name="Calibri", size=10, color="0F172A")
FONT_DATA_BOLD = Font(name="Calibri", size=10, bold=True, color="0F172A")
FONT_KPI_LBL = Font(name="Calibri", size=9, bold=True, color=C_SLATE)
FONT_KPI_VAL = Font(name="Calibri", size=11, bold=True, color=C_BLUE)
FONT_TOTAL = Font(name="Calibri", size=10, bold=True, color=C_NAVY)
FONT_GREEN = Font(name="Calibri", size=10, bold=True, color=C_GREEN_TXT)
FONT_RED = Font(name="Calibri", size=10, bold=True, color=C_RED_TXT)
FONT_SIG_LBL = Font(name="Calibri", size=10, bold=True, color=C_SLATE)
FONT_SIG_NAME = Font(name="Calibri", size=10, bold=True, underline="single", color="0F172A")

ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
ALIGN_LEFT_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True)
ALIGN_CENTER = Alignment(horizontal="center", vertical="center")
ALIGN_CENTER_WRAP = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")

FMT_RP = '"Rp "#,##0'
FMT_NUM = "#,##0"


def _apply_page_setup(ws, title_rows: str = "1:5", landscape: bool = True) -> None:
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape else ws.ORIENTATION_PORTRAIT
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = 0.35
    ws.page_margins.right = 0.35
    ws.page_margins.top = 0.45
    ws.page_margins.bottom = 0.45
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    if title_rows:
        ws.print_title_rows = title_rows
    ws.oddFooter.left.text = "SI RKM & Iuran RT.06"
    ws.oddFooter.right.text = "Halaman &P dari &N"


def _style_range(ws, cell_range: str, fill=None, border=None, font=None, alignment=None) -> None:
    for row in ws[cell_range]:
        for cell in row:
            if fill:
                cell.fill = fill
            if border:
                cell.border = border
            if font:
                cell.font = font
            if alignment:
                cell.alignment = alignment


def _write_banner(ws, max_col: int, org_name: str, subtitle: str) -> None:
    last_letter = get_column_letter(max_col)
    ws.merge_cells(f"A1:{last_letter}1")
    ws["A1"] = org_name.upper()
    _style_range(ws, f"A1:{last_letter}1", fill=FILL_BLUE, font=FONT_BANNER, alignment=ALIGN_CENTER)
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{last_letter}2")
    ws["A2"] = subtitle
    _style_range(ws, f"A2:{last_letter}2", fill=FILL_BLUE_LIGHT, font=FONT_SUBTITLE, alignment=ALIGN_CENTER)
    ws.row_dimensions[2].height = 20


def _write_signatures(
    ws, start_row: int, left_col: int, right_col: int, ketua: str, bendahara: str, span: int = 3
) -> None:
    ws.row_dimensions[start_row].height = 18
    l_end = left_col + span - 1
    r_end = right_col + span - 1

    ws.merge_cells(start_row=start_row, start_column=left_col, end_row=start_row, end_column=l_end)
    ws.merge_cells(start_row=start_row, start_column=right_col, end_row=start_row, end_column=r_end)
    c_l = ws.cell(row=start_row, column=left_col, value="Mengetahui, Ketua")
    c_r = ws.cell(row=start_row, column=right_col, value="Bendahara Keuangan")
    c_l.font = FONT_SIG_LBL
    c_r.font = FONT_SIG_LBL
    c_l.alignment = ALIGN_CENTER
    c_r.alignment = ALIGN_CENTER

    for blank_r in range(start_row + 1, start_row + 4):
        ws.row_dimensions[blank_r].height = 16

    name_row = start_row + 4
    ws.merge_cells(start_row=name_row, start_column=left_col, end_row=name_row, end_column=l_end)
    ws.merge_cells(start_row=name_row, start_column=right_col, end_row=name_row, end_column=r_end)
    n_l = ws.cell(row=name_row, column=left_col, value=(ketua or "-").upper())
    n_r = ws.cell(row=name_row, column=right_col, value=(bendahara or "-").upper())
    n_l.font = FONT_SIG_NAME
    n_r.font = FONT_SIG_NAME
    n_l.alignment = ALIGN_CENTER
    n_r.alignment = ALIGN_CENTER


def _build_sheet_data_pembayaran(wb, db: Session, setting: Setting | None, tahun: Optional[int], printed_at: str) -> None:
    ws = wb.active
    ws.title = "Data Pembayaran"

    org_name = (setting.nama_organisasi if setting else None) or "RKM & IURAN RT.06"
    alamat = ((setting.alamat if setting else None) or "").replace("\r\n", " ").replace("\n", " ").strip()
    periode_lbl = f"Tahun {tahun}" if tahun else "Semua Tahun"
    subtitle = f"LAPORAN DATA PEMBAYARAN IURAN WARGA ({periode_lbl})  •  {alamat + '  •  ' if alamat else ''}Dicetak: {printed_at}"
    _write_banner(ws, 9, org_name, subtitle)

    q = (
        db.query(PembayaranIuran, Warga.nama, Warga.alamat, User.nama_lengkap, User.username)
        .outerjoin(Warga, PembayaranIuran.id_warga == Warga.id)
        .outerjoin(User, PembayaranIuran.id_admin == User.id)
    )
    if tahun:
        q = q.filter(PembayaranIuran.tahun == tahun)
    rows = q.order_by(PembayaranIuran.tgl_bayar.desc(), PembayaranIuran.id.desc()).all()

    data_start = 6
    data_end = data_start + len(rows) - 1
    safe_end = max(data_start, data_end)

    # Row 3: Live KPI Bar (otomatis berubah saat filter aktif!)
    ws.row_dimensions[3].height = 24
    ws.merge_cells("A3:B3")
    ws["A3"] = "Jumlah Transaksi (Filter):"
    _style_range(ws, "A3:B3", fill=FILL_ZEBRA, border=BORDER_KPI, font=FONT_KPI_LBL, alignment=ALIGN_RIGHT)
    ws["C3"] = f"=SUBTOTAL(3,C{data_start}:C{safe_end})" if rows else 0
    ws["C3"].fill = FILL_BLUE_MID
    ws["C3"].border = BORDER_DATA
    ws["C3"].font = FONT_KPI_VAL
    ws["C3"].alignment = ALIGN_CENTER
    ws["C3"].number_format = FMT_NUM

    ws.merge_cells("D3:E3")
    ws["D3"] = "Total Nominal (Filter):"
    _style_range(ws, "D3:E3", fill=FILL_ZEBRA, border=BORDER_KPI, font=FONT_KPI_LBL, alignment=ALIGN_RIGHT)
    ws.merge_cells("F3:G3")
    ws["F3"] = f"=SUBTOTAL(9,G{data_start}:G{safe_end})" if rows else 0
    _style_range(ws, "F3:G3", fill=FILL_GREEN, border=BORDER_DATA, font=FONT_GREEN, alignment=ALIGN_RIGHT)
    ws["F3"].number_format = FMT_RP

    ws.merge_cells("H3:I3")
    ws["H3"] = "Gunakan panah filter di baris header"
    _style_range(ws, "H3:I3", fill=FILL_AMBER, border=BORDER_DATA, font=Font(name="Calibri", size=9, italic=True, color="92400E"), alignment=ALIGN_CENTER)

    ws.row_dimensions[4].height = 8

    # Row 5: Headers
    headers = ["No", "ID Warga", "Nama Warga", "Alamat", "Bulan", "Tahun", "Jumlah (Rp)", "Tanggal Bayar", "Petugas"]
    ws.row_dimensions[5].height = 25
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=5, column=col_idx, value=h)
        c.fill = FILL_NAVY
        c.font = FONT_HEADER
        c.border = BORDER_HEADER
        c.alignment = ALIGN_CENTER_WRAP

    # Rows 6..N: Data
    for idx, (p, nama, w_alamat, u_nama_lengkap, u_username) in enumerate(rows, start=1):
        r = data_start + idx - 1
        row_fill = FILL_WHITE if idx % 2 == 1 else FILL_ZEBRA
        petugas = (u_nama_lengkap or "").strip() or (u_username or "-")
        vals = [
            idx,
            p.id_warga,
            (nama or f"Warga #{p.id_warga}").upper(),
            (w_alamat or "-"),
            BULAN_NAMES[p.bulan] if 1 <= p.bulan <= 12 else str(p.bulan),
            p.tahun,
            int(p.jumlah or 0),
            p.tgl_bayar.strftime("%Y-%m-%d %H:%M") if p.tgl_bayar else "-",
            petugas,
        ]
        aligns = [
            ALIGN_CENTER, ALIGN_CENTER, ALIGN_LEFT, ALIGN_LEFT,
            ALIGN_CENTER, ALIGN_CENTER, ALIGN_RIGHT, ALIGN_CENTER, ALIGN_LEFT,
        ]
        for col_idx, (val, align) in enumerate(zip(vals, aligns), start=1):
            cell = ws.cell(row=r, column=col_idx, value=val)
            cell.fill = row_fill
            cell.border = BORDER_DATA
            cell.alignment = align
            cell.font = FONT_DATA_BOLD if col_idx == 3 else FONT_DATA
            if col_idx == 7:
                cell.number_format = FMT_RP
        ws.row_dimensions[r].height = 19

    # Total Footer Row
    total_row = (data_end + 1) if rows else (data_start + 1)
    if not rows:
        ws.merge_cells(f"A{data_start}:I{data_start}")
        empty_c = ws.cell(row=data_start, column=1, value="Belum ada data pembayaran.")
        empty_c.alignment = ALIGN_CENTER
        empty_c.font = FONT_SUBTITLE

    ws.merge_cells(f"A{total_row}:F{total_row}")
    ws[f"A{total_row}"] = f"TOTAL KESELURUHAN (TERFILTER: {len(rows)} baris)"
    _style_range(ws, f"A{total_row}:I{total_row}", fill=FILL_TOTAL, border=BORDER_TOTAL, font=FONT_TOTAL, alignment=ALIGN_RIGHT)
    ws[f"G{total_row}"] = f"=SUBTOTAL(9,G{data_start}:G{safe_end})" if rows else 0
    ws[f"G{total_row}"].number_format = FMT_RP
    ws[f"H{total_row}"] = f"=SUBTOTAL(3,C{data_start}:C{safe_end})" if rows else 0
    ws[f"H{total_row}"].number_format = '#,##0" transaksi"'
    ws[f"H{total_row}"].alignment = ALIGN_CENTER
    ws.row_dimensions[total_row].height = 24

    # AutoFilter & Freeze Panes
    if rows:
        ws.auto_filter.ref = f"A5:I{data_end}"
    else:
        ws.auto_filter.ref = "A5:I5"
    ws.freeze_panes = "A6"

    # Lebar kolom rapi
    col_widths = [6, 10, 28, 22, 13, 9, 17, 19, 18]
    for col_idx, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    _apply_page_setup(ws, title_rows="1:5", landscape=True)


def _build_sheet_matriks(wb, db: Session, setting: Setting | None, target_year: int, printed_at: str) -> None:
    ws = wb.create_sheet("Matriks 12 Bulan")

    org_name = (setting.nama_organisasi if setting else None) or "RKM & IURAN RT.06"
    biaya_per_bulan = int((setting.biaya_iuran_bulanan if setting else None) or 10000)
    target_tahunan = biaya_per_bulan * 12
    subtitle = f"MATRIKS PEMBAYARAN IURAN WARGA TAHUN {target_year}  •  Tarif: Rp {biaya_per_bulan:,.0f}/bln  •  Dicetak: {printed_at}".replace(",", ".")
    _write_banner(ws, 19, org_name, subtitle)

    warga_rows = db.query(Warga).filter(Warga.status == "aktif").order_by(Warga.nama.asc()).all()
    pay_rows = db.query(PembayaranIuran).filter(PembayaranIuran.tahun == target_year).all()
    pay_map: dict[int, dict[int, int]] = {}
    for p in pay_rows:
        pay_map.setdefault(p.id_warga, {})[int(p.bulan)] = int(p.jumlah or 0)

    data_start = 6
    data_end = data_start + len(warga_rows) - 1
    safe_end = max(data_start, data_end)

    # Row 3: Live KPI
    ws.row_dimensions[3].height = 24
    ws.merge_cells("A3:C3")
    ws["A3"] = "Warga Aktif (Filter):"
    _style_range(ws, "A3:C3", fill=FILL_ZEBRA, border=BORDER_KPI, font=FONT_KPI_LBL, alignment=ALIGN_RIGHT)
    ws["D3"] = f"=SUBTOTAL(3,C{data_start}:C{safe_end})" if warga_rows else 0
    ws["D3"].fill = FILL_BLUE_MID
    ws["D3"].border = BORDER_DATA
    ws["D3"].font = FONT_KPI_VAL
    ws["D3"].alignment = ALIGN_CENTER
    ws["D3"].number_format = FMT_NUM

    ws.merge_cells("E3:G3")
    ws["E3"] = "Total Terkumpul (Filter):"
    _style_range(ws, "E3:G3", fill=FILL_ZEBRA, border=BORDER_KPI, font=FONT_KPI_LBL, alignment=ALIGN_RIGHT)
    ws.merge_cells("H3:J3")
    ws["H3"] = f"=SUBTOTAL(9,Q{data_start}:Q{safe_end})" if warga_rows else 0
    _style_range(ws, "H3:J3", fill=FILL_GREEN, border=BORDER_DATA, font=FONT_GREEN, alignment=ALIGN_RIGHT)
    ws["H3"].number_format = FMT_RP

    ws.merge_cells("K3:M3")
    ws["K3"] = "Total Sisa / Tunggakan:"
    _style_range(ws, "K3:M3", fill=FILL_ZEBRA, border=BORDER_KPI, font=FONT_KPI_LBL, alignment=ALIGN_RIGHT)
    ws.merge_cells("N3:P3")
    ws["N3"] = f"=SUBTOTAL(9,R{data_start}:R{safe_end})" if warga_rows else 0
    _style_range(ws, "N3:P3", fill=FILL_RED, border=BORDER_DATA, font=FONT_RED, alignment=ALIGN_RIGHT)
    ws["N3"].number_format = FMT_RP

    ws.merge_cells("Q3:S3")
    ws["Q3"] = "Hijau = Lunas | Merah = Belum"
    _style_range(ws, "Q3:S3", fill=FILL_AMBER, border=BORDER_DATA, font=Font(name="Calibri", size=9, italic=True, color="92400E"), alignment=ALIGN_CENTER)

    ws.row_dimensions[4].height = 8

    # Row 5: Headers (A..S = 19 cols)
    headers = ["No", "ID", "Nama Warga", "No. HP"] + BULAN_SHORT[1:] + ["Total Bayar", "Sisa", "Status"]
    ws.row_dimensions[5].height = 25
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=5, column=col_idx, value=h)
        c.fill = FILL_NAVY
        c.font = FONT_HEADER
        c.border = BORDER_HEADER
        c.alignment = ALIGN_CENTER_WRAP

    for idx, w in enumerate(warga_rows, start=1):
        r = data_start + idx - 1
        row_fill = FILL_WHITE if idx % 2 == 1 else FILL_ZEBRA
        w_paid = pay_map.get(w.id, {})

        c_no = ws.cell(row=r, column=1, value=idx)
        c_id = ws.cell(row=r, column=2, value=w.id)
        c_nama = ws.cell(row=r, column=3, value=w.nama.upper())
        c_hp = ws.cell(row=r, column=4, value=w.no_hp or "-")
        for c, al, fn in [
            (c_no, ALIGN_CENTER, FONT_DATA),
            (c_id, ALIGN_CENTER, FONT_DATA_BOLD),
            (c_nama, ALIGN_LEFT, FONT_DATA_BOLD),
            (c_hp, ALIGN_CENTER, FONT_DATA),
        ]:
            c.fill = row_fill
            c.border = BORDER_DATA
            c.alignment = al
            c.font = fn

        for m in range(1, 13):
            col_idx = 4 + m
            amt = w_paid.get(m, 0)
            cell = ws.cell(row=r, column=col_idx, value=amt if amt > 0 else 0)
            cell.border = BORDER_DATA
            cell.alignment = ALIGN_RIGHT
            cell.number_format = FMT_NUM
            if amt > 0:
                cell.fill = FILL_GREEN
                cell.font = FONT_GREEN
            else:
                cell.fill = FILL_RED
                cell.font = Font(name="Calibri", size=9, color=C_RED_TXT)

        # Rumus dinamis Total Bayar, Sisa, Status
        c_tot = ws.cell(row=r, column=17, value=f"=SUM(E{r}:P{r})")
        c_tot.fill = row_fill
        c_tot.border = BORDER_DATA
        c_tot.alignment = ALIGN_RIGHT
        c_tot.font = FONT_DATA_BOLD
        c_tot.number_format = FMT_NUM

        c_sisa = ws.cell(row=r, column=18, value=f"=MAX(0,{target_tahunan}-Q{r})")
        total_paid_num = sum(w_paid.values())
        sisa_num = max(0, target_tahunan - total_paid_num)
        c_sisa.fill = FILL_GREEN if sisa_num <= 0 else FILL_RED
        c_sisa.font = FONT_GREEN if sisa_num <= 0 else FONT_RED
        c_sisa.border = BORDER_DATA
        c_sisa.alignment = ALIGN_RIGHT
        c_sisa.number_format = FMT_NUM

        c_st = ws.cell(row=r, column=19, value=f'=IF(R{r}<=0,"LUNAS","BELUM")')
        c_st.fill = FILL_GREEN if sisa_num <= 0 else FILL_RED
        c_st.font = FONT_GREEN if sisa_num <= 0 else FONT_RED
        c_st.border = BORDER_DATA
        c_st.alignment = ALIGN_CENTER
        ws.row_dimensions[r].height = 19

    # Total Footer Row
    total_row = (data_end + 1) if warga_rows else (data_start + 1)
    ws.merge_cells(f"A{total_row}:D{total_row}")
    ws[f"A{total_row}"] = "TOTAL PER BULAN (TERFILTER)"
    _style_range(ws, f"A{total_row}:S{total_row}", fill=FILL_TOTAL, border=BORDER_TOTAL, font=FONT_TOTAL, alignment=ALIGN_RIGHT)
    ws[f"A{total_row}"].alignment = ALIGN_CENTER
    for col_idx in range(5, 19):
        col_let = get_column_letter(col_idx)
        c = ws.cell(row=total_row, column=col_idx, value=f"=SUBTOTAL(9,{col_let}{data_start}:{col_let}{safe_end})" if warga_rows else 0)
        c.number_format = FMT_NUM
    ws.cell(row=total_row, column=19, value=f'=COUNTIF(S{data_start}:S{safe_end},"LUNAS")&" Lunas"' if warga_rows else "0 Lunas").alignment = ALIGN_CENTER
    ws.row_dimensions[total_row].height = 24

    # Tanda tangan
    _write_signatures(
        ws,
        start_row=total_row + 2,
        left_col=2,
        right_col=15,
        ketua=(setting.ketua if setting else "") or "-",
        bendahara=(setting.bendahara if setting else "") or "-",
    )

    ws.auto_filter.ref = f"A5:S{data_end if warga_rows else 5}"
    ws.freeze_panes = "D6"

    col_widths = [5, 8, 26, 15] + [9.5] * 12 + [13, 12, 10]
    for col_idx, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    _apply_page_setup(ws, title_rows="1:5", landscape=True)


def _build_sheet_ringkasan(wb, db: Session, setting: Setting | None, printed_at: str) -> None:
    ws = wb.create_sheet("Ringkasan Realisasi")

    org_name = (setting.nama_organisasi if setting else None) or "RKM & IURAN RT.06"
    link_cek = (setting.link_cek if setting else None) or "https://sirkm.arscomcopy.com/cek"
    _write_banner(ws, 5, org_name, f"RINGKASAN REALISASI KEUANGAN  •  Dicetak: {printed_at}")

    total_iuran = int(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    kas_masuk = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "masuk").scalar() or 0)
    kas_keluar = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "keluar").scalar() or 0)
    yasin_masuk = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "masuk").scalar() or 0)
    yasin_keluar = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "keluar").scalar() or 0)

    ws.row_dimensions[3].height = 10

    # Tabel 1: Ringkasan Kas RKM & Kas Yasinan
    headers = ["No", "Uraian Pos Keuangan", "Pemasukan (Rp)", "Pengeluaran (Rp)", "Saldo Akhir (Rp)"]
    ws.row_dimensions[4].height = 25
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=col_idx, value=h)
        c.fill = FILL_NAVY
        c.font = FONT_HEADER
        c.border = BORDER_HEADER
        c.alignment = ALIGN_CENTER_WRAP

    summary_rows = [
        (1, "Total Iuran Warga", total_iuran, 0, "=C5-D5"),
        (2, "Kas Umum RT (Lainnya)", kas_masuk, kas_keluar, "=C6-D6"),
        (3, "Saldo Kas RKM (Iuran + Umum)", "=C5+C6", "=D5+D6", "=C7-D7"),
        (4, "Kas Yasinan (Terpisah)", yasin_masuk, yasin_keluar, "=C8-D8"),
    ]
    for idx, (no, lbl, masuk, keluar, saldo_f) in enumerate(summary_rows):
        r = 5 + idx
        is_rkm_total = idx == 2
        row_fill = FILL_BLUE_MID if is_rkm_total else (FILL_GREEN if idx == 3 else (FILL_WHITE if idx % 2 == 0 else FILL_ZEBRA))
        fn = FONT_TOTAL if is_rkm_total else (FONT_GREEN if idx == 3 else FONT_DATA_BOLD)
        bdr = BORDER_TOTAL if is_rkm_total else BORDER_DATA

        ws.cell(row=r, column=1, value=no).alignment = ALIGN_CENTER
        ws.cell(row=r, column=2, value=lbl).alignment = ALIGN_LEFT
        ws.cell(row=r, column=3, value=masuk).alignment = ALIGN_RIGHT
        ws.cell(row=r, column=4, value=keluar).alignment = ALIGN_RIGHT
        ws.cell(row=r, column=5, value=saldo_f).alignment = ALIGN_RIGHT
        for col_idx in range(1, 6):
            c = ws.cell(row=r, column=col_idx)
            c.fill = row_fill
            c.border = bdr
            c.font = fn
            if col_idx in (3, 4, 5):
                c.number_format = FMT_RP
        ws.row_dimensions[r].height = 22

    # Tabel 2: Rekap Iuran Per Tahun
    ws.row_dimensions[10].height = 22
    ws.merge_cells("A10:E10")
    t2 = ws["A10"]
    t2.value = "REKAPITULASI IURAN WARGA PER TAHUN"
    _style_range(ws, "A10:E10", fill=FILL_BLUE_LIGHT, border=BORDER_DATA, font=FONT_KPI_VAL, alignment=ALIGN_LEFT)

    t2_headers = ["No", "Tahun", "Jumlah Transaksi", "Warga Membayar", "Total Nominal (Rp)"]
    ws.row_dimensions[11].height = 24
    for col_idx, h in enumerate(t2_headers, start=1):
        c = ws.cell(row=11, column=col_idx, value=h)
        c.fill = FILL_NAVY
        c.font = FONT_HEADER
        c.border = BORDER_HEADER
        c.alignment = ALIGN_CENTER_WRAP

    year_stats = (
        db.query(
            PembayaranIuran.tahun,
            func.count(PembayaranIuran.id),
            func.count(func.distinct(PembayaranIuran.id_warga)),
            func.coalesce(func.sum(PembayaranIuran.jumlah), 0),
        )
        .group_by(PembayaranIuran.tahun)
        .order_by(PembayaranIuran.tahun.asc())
        .all()
    )

    yr_start = 12
    for idx, (yr, tx_cnt, w_cnt, nom) in enumerate(year_stats, start=1):
        r = yr_start + idx - 1
        row_fill = FILL_WHITE if idx % 2 == 1 else FILL_ZEBRA
        vals = [idx, yr, int(tx_cnt or 0), int(w_cnt or 0), int(nom or 0)]
        aligns = [ALIGN_CENTER, ALIGN_CENTER, ALIGN_CENTER, ALIGN_CENTER, ALIGN_RIGHT]
        for col_idx, (val, al) in enumerate(zip(vals, aligns), start=1):
            c = ws.cell(row=r, column=col_idx, value=val)
            c.fill = row_fill
            c.border = BORDER_DATA
            c.alignment = al
            c.font = FONT_DATA_BOLD if col_idx in (2, 5) else FONT_DATA
            if col_idx in (3, 4):
                c.number_format = FMT_NUM
            elif col_idx == 5:
                c.number_format = FMT_RP
        ws.row_dimensions[r].height = 20

    yr_end = yr_start + len(year_stats) - 1
    safe_yr_end = max(yr_start, yr_end)
    yr_total_row = (yr_end + 1) if year_stats else (yr_start + 1)
    ws.merge_cells(f"A{yr_total_row}:B{yr_total_row}")
    ws[f"A{yr_total_row}"] = "TOTAL KESELURUHAN"
    _style_range(ws, f"A{yr_total_row}:E{yr_total_row}", fill=FILL_TOTAL, border=BORDER_TOTAL, font=FONT_TOTAL, alignment=ALIGN_CENTER)
    ws[f"C{yr_total_row}"] = f"=SUBTOTAL(9,C{yr_start}:C{safe_yr_end})" if year_stats else 0
    ws[f"C{yr_total_row}"].number_format = FMT_NUM
    ws[f"D{yr_total_row}"] = "-"
    ws[f"E{yr_total_row}"] = f"=SUBTOTAL(9,E{yr_start}:E{safe_yr_end})" if year_stats else 0
    ws[f"E{yr_total_row}"].number_format = FMT_RP
    ws[f"E{yr_total_row}"].alignment = ALIGN_RIGHT
    ws.row_dimensions[yr_total_row].height = 23

    ws.auto_filter.ref = f"A11:E{yr_end if year_stats else 11}"

    # Link cek pembayaran
    info_row = yr_total_row + 2
    ws.merge_cells(f"A{info_row}:E{info_row}")
    ws[f"A{info_row}"] = f"Cek Riwayat & Status Pembayaran Warga: {link_cek}"
    _style_range(
        ws,
        f"A{info_row}:E{info_row}",
        fill=FILL_BLUE_LIGHT,
        border=BORDER_DATA,
        font=Font(name="Calibri", size=10, bold=True, color=C_BLUE),
        alignment=ALIGN_CENTER,
    )
    ws.row_dimensions[info_row].height = 22

    _write_signatures(
        ws,
        start_row=info_row + 2,
        left_col=1,
        right_col=4,
        ketua=(setting.ketua if setting else "") or "-",
        bendahara=(setting.bendahara if setting else "") or "-",
        span=2,
    )

    col_widths = [6, 30, 20, 20, 22]
    for col_idx, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    _apply_page_setup(ws, title_rows="1:2", landscape=False)


def build_pembayaran_excel(db: Session, tahun: Optional[int] = None) -> bytes:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    printed_at = datetime.now().strftime("%d-%m-%Y %H:%M")
    target_year = tahun or date.today().year

    wb = openpyxl.Workbook()
    _build_sheet_data_pembayaran(wb, db, setting, tahun, printed_at)
    _build_sheet_matriks(wb, db, setting, target_year, printed_at)
    _build_sheet_ringkasan(wb, db, setting, printed_at)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()

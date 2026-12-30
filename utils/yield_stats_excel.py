# utils/yield_stats_excel.py
import re
import shutil
from copy import copy
from datetime import datetime
from pathlib import Path
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter

from utils.yield_mapping import MAIN_HEADERS, FAULT_SUB_HEADERS, ROW_KEYS

ET_INPUT_COL = ROW_KEYS.index("ET投入数") + 1
ET_FAIL_COL  = ROW_KEYS.index("ET不良数") + 1
ORDER_COL    = ROW_KEYS.index("工单") + 1
PASS_COL     = ROW_KEYS.index("PASS数量") + 1
TOTAL_IN_COL = ROW_KEYS.index("总投入") + 1
GOOD_COL     = ROW_KEYS.index("良品") + 1
RATE_COL     = ROW_KEYS.index("出货率") + 1

MERGE_COLS = [
    ROW_KEYS.index("日期") + 1,
    ROW_KEYS.index("周期") + 1,
    ROW_KEYS.index("规格") + 1,
    ROW_KEYS.index("料号") + 1,
    ROW_KEYS.index("颗粒料号") + 1,
    ROW_KEYS.index("PCB 料号") + 1,
    ET_INPUT_COL, ET_FAIL_COL, ORDER_COL,
    # ★ T-EXT / T-SMT 与 ET 一样跨 MT/MT2 合并
    ROW_KEYS.index("T-EXT投入数") + 1,
    ROW_KEYS.index("T-EXT FAIL数") + 1,
    ROW_KEYS.index("T-EXT 一次通过率") + 1,
    ROW_KEYS.index("T-SMT投入数") + 1,
    ROW_KEYS.index("T-SMT FAIL数") + 1,
    ROW_KEYS.index("T-SMT 一次通过率") + 1,
]
PRODUCT_COLS = [
    ROW_KEYS.index("规格") + 1,
    ROW_KEYS.index("料号") + 1,
    ROW_KEYS.index("颗粒料号") + 1,
    ROW_KEYS.index("PCB 料号") + 1,
]


def find_latest_output(data_dir: Path) -> Path | None:
    data_dir = Path(data_dir)
    if not data_dir.exists(): return None
    pat = re.compile(r"^生产出货_(\d{8})\.xlsx$")
    best, best_date = None, ""
    for f in data_dir.iterdir():
        if f.is_file():
            m = pat.match(f.name)
            if m and m.group(1) > best_date:
                best_date, best = m.group(1), f
    return best


def init_from_template(template_path: Path, output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if template_path and Path(template_path).exists():
        shutil.copyfile(template_path, output_path)
    else:
        wb = Workbook()
        wb.active.title = "Sheet1"
        wb.save(output_path)
        wb.close()
    return output_path


def get_or_create_output(data_dir: Path, template_path: Path | None) -> Path:
    today = datetime.now().strftime("%Y%m%d")
    today_file = Path(data_dir) / f"生产出货_{today}.xlsx"
    if today_file.exists():
        return today_file
    latest = find_latest_output(data_dir)
    if latest and latest.exists():
        shutil.copyfile(latest, today_file)
        return today_file
    return init_from_template(template_path, today_file)


def order_exists(path: Path, product_code: str, order_no: str) -> bool:
    if not path.exists(): return False
    def strip_suffix(s): return re.sub(r"-\d+$", "", str(s).strip())
    wb = load_workbook(path, read_only=True)
    try:
        if product_code not in wb.sheetnames: return False
        ws = wb[product_code]
        target = strip_suffix(order_no)
        for row in ws.iter_rows(min_row=3, min_col=ORDER_COL,
                                max_col=ORDER_COL, values_only=True):
            if row and strip_suffix(str(row[0])) == target:
                return True
        return False
    finally:
        wb.close()


def _unmerge_cols(ws, cols):
    """只取消第3行及以后的数据区合并，不碰表头1、2行"""
    for mr in list(ws.merged_cells.ranges):
        if mr.min_col in cols and mr.min_row >= 3:
            try:
                ws.unmerge_cells(str(mr))
            except Exception:
                pass


def _merge_product_cols(ws):
    data_start = 3
    data_end = ws.max_row
    if data_end <= data_start: return
    _unmerge_cols(ws, tuple(PRODUCT_COLS))
    for col in PRODUCT_COLS:
        ws.merge_cells(start_row=data_start, start_column=col,
                       end_row=data_end, end_column=col)
        ws.cell(row=data_start, column=col).alignment = \
            Alignment(horizontal="center", vertical="center")


def _color_rpm_orders(ws):
    green = PatternFill(start_color="C6EFCE", end_color="C6EFCE",
                        fill_type="solid")
    for r in range(3, ws.max_row + 1):
        v = ws.cell(row=r, column=ORDER_COL).value
        if v and str(v).strip().upper().startswith("RPM"):
            ws.cell(row=r, column=ORDER_COL).fill = green


def _remove_non_product_sheets(wb, product_code: str):
    """只删模板占位 sheet，保留 summary/历史更新/其他料号 sheet"""
    for name in list(wb.sheetnames):
        if name == product_code:
            continue
        if name in ("Sheet1", "Sheet0", "模板"):
            try:
                wb.remove(wb[name])
            except Exception:
                pass


def check_sheet_header(path: Path, product_code: str,
                       template_path: Path, log_callback=None):
    """
    在汇总之前调用：如果 path 里已有 product_code sheet，校验其表头（两行）
    与模板是否一致；不一致抛 ValueError。sheet 不存在时跳过（新建时从模板复制）。
    """
    def log(msg):
        if log_callback:
            log_callback(msg)

    if not path.exists() or not template_path or not Path(template_path).exists():
        return
    wb = load_workbook(path, read_only=True)
    try:
        if product_code not in wb.sheetnames:
            return   # 料号 sheet 还不存在，新建时从模板复制，不用校验
        ws = wb[product_code]
        # 读当前表两行
        cur_r1 = [str(ws.cell(row=1, column=c).value or "").strip()
                  for c in range(1, len(ROW_KEYS) + 1)]
        cur_r2 = [str(ws.cell(row=2, column=c).value or "").strip()
                  for c in range(1, len(ROW_KEYS) + 1)]
    finally:
        wb.close()

    wb_t = load_workbook(template_path, read_only=True)
    try:
        t_ws = wb_t.worksheets[0]
        tmpl_r1 = [str(t_ws.cell(row=1, column=c).value or "").strip()
                   for c in range(1, len(ROW_KEYS) + 1)]
        tmpl_r2 = [str(t_ws.cell(row=2, column=c).value or "").strip()
                   for c in range(1, len(ROW_KEYS) + 1)]
    finally:
        wb_t.close()

    log(f"   📋 表头校验：模板 vs 当前表（{product_code}）")
    log(f"   📋 模板第1行: {tmpl_r1}")
    log(f"   📋 当前表第1行: {cur_r1}")
    log(f"   📋 模板第2行: {tmpl_r2}")
    log(f"   📋 当前表第2行: {cur_r2}")

    diffs = []
    for i, (a, b) in enumerate(zip(tmpl_r1, cur_r1), start=1):
        if a != b:
            diffs.append(f"第1行第{i}列: 模板='{a}' vs 当前表='{b}'")
    for i, (a, b) in enumerate(zip(tmpl_r2, cur_r2), start=1):
        if a != b:
            diffs.append(f"第2行第{i}列: 模板='{a}' vs 当前表='{b}'")

    if diffs:
        msg = ("料号 sheet 表头与模板不一致，无法新增：\n"
               + "\n".join(diffs[:20]))
        if len(diffs) > 20:
            msg += f"\n...(共 {len(diffs)} 处差异)"
        raise ValueError(msg)
    log("   ✅ 表头校验通过")


def append_order_rows(path: Path, product_code: str, rows: list,
                      is_new_order: bool = False,
                      template_path: Path | None = None,
                      log_callback=None):
    if path.exists():
        wb = load_workbook(path)
    else:
        wb = Workbook()
        wb.remove(wb.active)

    if product_code in wb.sheetnames:
        ws = wb[product_code]
    else:
        # ★ 从模板文件读表头（不是当前输出文件的第1个 sheet，那可能是 summary）
        ws = wb.create_sheet(title=product_code)
        if template_path and Path(template_path).exists():
            wb_t = load_workbook(template_path)
            src_ws = wb_t.worksheets[0]
            for r in range(1, 3):
                ws.row_dimensions[r].height = src_ws.row_dimensions[r].height
                for c in range(1, src_ws.max_column + 1):
                    s = src_ws.cell(row=r, column=c)
                    d = ws.cell(row=r, column=c, value=s.value)
                    if s.has_style:
                        d.font = copy(s.font)
                        d.fill = copy(s.fill)
                        d.border = copy(s.border)
                        d.alignment = copy(s.alignment)
                        d.number_format = s.number_format
            for col_letter, dim in src_ws.column_dimensions.items():
                if dim.width:
                    ws.column_dimensions[col_letter].width = dim.width
            for mr in src_ws.merged_cells.ranges:
                if mr.min_row <= 2:
                    ws.merge_cells(str(mr))
            wb_t.close()
        ws.sheet_view.showGridLines = True

    # 写入数据
    start_row = ws.max_row + 1
    if start_row < 3 or ws.cell(row=start_row, column=1).value is not None:
        start_row = max(3, start_row)

    current_row = start_row
    groups = []
    for r in rows:
        span = r.get("_merge_span", 0)
        values = [r.get(k, "") for k in ROW_KEYS]
        for col_idx, val in enumerate(values, start=1):
            ws.cell(row=current_row, column=col_idx, value=val)
        if span and span > 1:
            groups.append((current_row, span))
        current_row += 1

    for first_row, span in groups:
        end_row = first_row + span - 1
        for col in MERGE_COLS:
            ws.merge_cells(start_row=first_row, start_column=col,
                           end_row=end_row, end_column=col)
            cell = ws.cell(row=first_row, column=col)
            cell.alignment = Alignment(horizontal="center", vertical="center")

    _remove_non_product_sheets(wb, product_code)
    # ★ 不再计算/写总投入·良品·出货率（保留历史值，新行留空）
    _merge_product_cols(ws)
    _color_rpm_orders(ws)

    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for r in range(3, current_row):
        for c in range(1, len(ROW_KEYS) + 1):
            ws.cell(row=r, column=c).border = border
            ws.cell(row=r, column=c).alignment = Alignment(
                horizontal="center", vertical="center")

    def _col(key):
        return get_column_letter(ROW_KEYS.index(key) + 1)
    ws.column_dimensions[_col("规格")].width = 35
    ws.column_dimensions[_col("测试条件")].width = 55
    ws.column_dimensions[_col("备注")].width = 60

    wb.save(path)
    wb.close()


def resolve_base_for_header_check(data_dir: Path, template_path: Path | None) -> Path | None:
    """
    返回"今天输出文件的基准文件"（用于表头校验）：
    - 今天文件已存在 → 返回它
    - 不存在 → 返回历史最新文件（会复制它）或模板（会复制它）
    都不存在返回 None
    """
    today = datetime.now().strftime("%Y%m%d")
    today_file = Path(data_dir) / f"生产出货_{today}.xlsx"
    if today_file.exists():
        return today_file
    latest = find_latest_output(data_dir)
    if latest and latest.exists():
        return latest
    if template_path and Path(template_path).exists():
        return template_path
    return None
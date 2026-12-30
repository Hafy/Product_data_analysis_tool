# parsers/yield_stats_parser.py
"""良率统计：解析单工单源文件，返回按工序多行"""
import re
from pathlib import Path
from datetime import datetime
from collections import Counter, defaultdict

import pandas as pd

from utils.yield_mapping import (
    MES_FAULT_TYPES, FAIL_PHENOMENON_TYPES,
    MT_AUTO_FAIL_KEYWORD, normalize_fault,
)


def strip_order_suffix(order: str) -> str:
    s = str(order).strip()
    return re.sub(r"-\d+$", "", s)


def locate_order_files(root: Path, product_code: str, order_no: str):
    """在 <数据目录>/<料号>/<工单号>/ 子目录里扫描源文件"""
    order_dir = (Path(root) / str(product_code).strip()
                 / strip_order_suffix(order_no))
    if not order_dir.exists() or not order_dir.is_dir():
        raise FileNotFoundError(
            f"未找到工单文件夹: {order_dir}\n"
            f"请把该工单的源文件放到此文件夹下")

    candidates = [f for f in order_dir.iterdir() if f.is_file()]

    def extract_date(name):
        m = re.findall(r"(\d{8})", name)
        return m[-1] if m else None

    result = {"fail_files": [], "mes": None, "rate": None,
              "order_dir": order_dir}
    dates = set()
    for f in candidates:
        name = f.name
        d = extract_date(name)
        if d:
            dates.add(d)
        if "MES_MT_DDR5报表" in name:
            result["mes"] = f
        elif "工位直通率报表" in name:
            result["rate"] = f
        elif "Fail数明细报表" in name:
            result["fail_files"].append(f)

    if not result["mes"] or not result["rate"] or not result["fail_files"]:
        missing = []
        if not result["mes"]: missing.append("MES_MT_DDR5报表")
        if not result["rate"]: missing.append("工位直通率报表")
        if not result["fail_files"]: missing.append("Fail数明细报表")
        raise ValueError(
            f"工单文件夹 {order_dir.name} 缺少必需文件: {missing}")

    if len(dates) > 1:
        raise ValueError(f"文件名日期不一致: {sorted(dates)}，请确认同一批次")
    result["date"] = dates.pop() if dates else datetime.now().strftime("%Y%m%d")
    return result


def parse_rate_report(file: Path):
    """ET不良=三次Fail数；MT/MT2 取一次Fail数；读 T-EXT/T-SMT；读产品编码校验；
    T-EXT 一次Fail=0 且 T-EXT投入>T-SMT投入 时自动修正（MES 系统记错）"""
    df = pd.read_excel(file, header=0)
    df.columns = [str(c).strip() for c in df.columns]

    proc_col  = next((c for c in df.columns if c == "工序"), None)
    in_col    = next((c for c in df.columns if c == "投入数"), None)
    fail1_col = next((c for c in df.columns if c == "一次Fail数"), None)
    fail3_col = next((c for c in df.columns if c == "三次Fail数"), None)
    pass1_col = next((c for c in df.columns if "一次通过率" in c), None)
    prod_col  = next((c for c in df.columns if c == "产品编码"), None)

    if not (proc_col and in_col and fail1_col):
        raise ValueError(
            f"工位直通率报表列名不符合预期: {df.columns.tolist()}")

    def to_int(v):
        try:
            return int(float(v))
        except (ValueError, TypeError):
            return 0

    et_input = et_fail = 0
    mt = mt2 = None
    ext = smt = None
    file_product_code = ""

    for _, row in df.iterrows():
        if prod_col and pd.notna(row[prod_col]) and not file_product_code:
            file_product_code = str(row[prod_col]).strip()

        proc = str(row[proc_col]).strip().upper()
        inp  = to_int(row[in_col])
        fail1 = to_int(row[fail1_col])
        fail3 = to_int(row[fail3_col]) if fail3_col else 0
        rate_str = ""
        if pass1_col and pd.notna(row[pass1_col]):
            rate_str = str(row[pass1_col]).strip()

        if proc == "ET":
            et_input += inp
            et_fail = fail3
        elif proc == "MT":
            mt = {"input": inp, "fail": fail1}
        elif proc == "MT2":
            mt2 = {"input": inp, "fail": fail1}
        elif proc == "T-EXT":
            ext = {"input": inp, "fail": fail1, "rate": rate_str}
        elif proc == "T-SMT":
            smt = {"input": inp, "fail": fail1, "rate": rate_str}

    # ★ T-EXT 修正：一次Fail=0 且 T-EXT投入 > T-SMT投入 → MES 记错，自动修正
    ext_note = ""
    if ext and smt:
        ext_in   = ext.get("input", 0)
        ext_fail = ext.get("fail", 0)
        smt_in   = smt.get("input", 0)
        if ext_fail == 0 and smt_in < ext_in:
            corrected_fail = ext_in - smt_in
            corrected_rate = (f"{smt_in / ext_in * 100:.2f}%"
                              if ext_in else "/")
            ext["fail"] = corrected_fail
            ext["rate"] = corrected_rate
            ext_note = (
                f"T-EXT 一次Fail数 MES 原值为0，与 T-EXT投入({ext_in})/"
                f"T-SMT投入({smt_in}) 不符，已修正为 {corrected_fail}，"
                f"通过率修正为 {corrected_rate}")

    return {"et_input": et_input, "et_fail_total": et_fail,
            "mt": mt, "mt2": mt2,
            "ext": ext, "smt": smt,
            "ext_note": ext_note,
            "product_code": file_product_code}


def parse_mes_report(file: Path):
    df = pd.read_excel(file, header=0)
    df.columns = [str(c).strip() for c in df.columns]

    unit_col = next((c for c in df.columns if c == "制造单元"), None)
    units = ({str(v).strip() for v in df[unit_col].dropna()
              if str(v).strip()} if unit_col else set())
    if len(units) > 1:
        raise ValueError(f"MES 报表包含多个制造单元: {sorted(units)}")
    unit = units.pop() if units else ""

    cond_col  = next((c for c in df.columns if "运行参数" in c), None)
    sn_col = next((c for c in df.columns if c == "LotID号"), None)
    if sn_col is None:
        sn_col = next((c for c in df.columns if "SN" in c.upper()), None)
    fault_col = next((c for c in df.columns if "失效模式" in c), None)
    proc_col  = next((c for c in df.columns if c == "工序"), None)

    cond_counter = defaultdict(Counter)
    if cond_col:
        for _, row in df.iterrows():
            v = row[cond_col]
            if pd.isna(v):
                continue
            s = str(v).strip()
            if not s or not re.match(r"^\d+-", s):
                continue
            proc = (str(row[proc_col]).strip().upper()
                    if proc_col and pd.notna(row[proc_col]) else "MT")
            cond_counter[proc][s] += 1

    condition_by_proc = {}
    condition_multi = {}
    for proc, cnt in cond_counter.items():
        if not cnt:
            continue
        top_cond, _ = cnt.most_common(1)[0]
        condition_by_proc[proc] = top_cond
        if len(cnt) > 1:
            condition_multi[proc] = list(cnt.keys())

    by_proc = {}
    if sn_col and fault_col:
        grouped = defaultdict(lambda: defaultdict(list))
        for _, row in df.iterrows():
            sn = str(row[sn_col]).strip() if pd.notna(row[sn_col]) else ""
            fm = row[fault_col]
            proc = (str(row[proc_col]).strip().upper()
                    if proc_col and pd.notna(row[proc_col]) else "MT")
            if not sn or pd.isna(fm):
                continue
            mode = normalize_fault(fm)
            if mode and mode != "空白":
                grouped[proc][sn].append(mode)

        for proc, sn_map in grouped.items():
            fault_counter = Counter()
            mode_changes = []
            sn_modes_out = {}
            for sn, modes in sn_map.items():
                uniq = list(dict.fromkeys(modes))
                sn_modes_out[sn] = uniq
                for m in uniq:
                    fault_counter[m] += 1
                if len(uniq) > 1:
                    mode_changes.append((sn, uniq))
            by_proc[proc] = {
                "fault_counts": dict(fault_counter),
                "fail_sn_count": len(sn_map),
                "mode_changes": mode_changes,
                "sn_modes": sn_modes_out,
            }

    return {"condition_by_proc": condition_by_proc,
            "condition_multi": condition_multi,
            "制造单元": unit,
            "by_proc": by_proc}


def parse_fail_detail(file: Path):
    df = pd.read_excel(file, header=0)
    df.columns = [str(c).strip() for c in df.columns]

    ph_col   = next((c for c in df.columns if "不良现象" in c), None)
    sn_col   = next((c for c in df.columns
                     if "产品条码" in c or "条码" in c or c.upper() == "SN"),
                    None)
    proc_col = next((c for c in df.columns if c == "工序"), None)

    if not ph_col:
        raise ValueError(f"一次Fail明细缺少「不良现象」列: {df.columns.tolist()}")

    by_proc = defaultdict(Counter)
    sn_phen_by_proc = defaultdict(lambda: defaultdict(set))

    for _, row in df.iterrows():
        v = row[ph_col]
        if pd.isna(v):
            continue
        s = str(v).strip()
        proc = (str(row[proc_col]).strip().upper()
                if proc_col and pd.notna(row[proc_col]) else "MT")
        sn = (str(row[sn_col]).strip()
              if sn_col and pd.notna(row[sn_col]) else "")

        if not s:
            by_proc[proc]["空白"] += 1
            if sn:
                sn_phen_by_proc[proc][sn].add("空白")
            continue
        if MT_AUTO_FAIL_KEYWORD in s:
            continue

        matched = None
        for t in FAIL_PHENOMENON_TYPES:
            if t.upper() in s.upper():
                matched = t
                break
        if not matched:
            if "温度" in s or "TEMP" in s.upper():
                matched = "温度错误"

        key = matched or s
        by_proc[proc][key] += 1
        if sn:
            sn_phen_by_proc[proc][sn].add(key)

    return {
        "by_proc": {p: dict(c) for p, c in by_proc.items()},
        "sn_phen_by_proc": {
            p: {sn: sorted(s) for sn, s in m.items()}
            for p, m in sn_phen_by_proc.items()
        },
    }


def _ext_smt_cells(d):
    """把 ext/smt 字典转成 (投入, FAIL, 通过率) 三元组；None → ('/','/','/')"""
    if not d:
        return "/", "/", "/"
    inp = d.get("input", 0)
    fail = d.get("fail", 0)
    rate = d.get("rate", "") or ""
    if not rate and inp:
        rate = f"{(inp - fail) / inp * 100:.2f}%"
    return inp, fail, rate or "/"


def build_order_rows(order_no: str, date_str: str, product_code: str,
                     files: dict, product_map: dict):
    rate = parse_rate_report(files["rate"])
    mes  = parse_mes_report(files["mes"])

    file_code = rate.get("product_code", "")
    if file_code and file_code != product_code:
        raise ValueError(
            f"料号校验失败：输入料号为 {product_code}，"
            f"但工位直通率报表里的产品编码为 {file_code}，请检查是否选错料号")

    mes_unit = mes.get("制造单元", "")
    if mes_unit and strip_order_suffix(mes_unit) != strip_order_suffix(order_no):
        raise ValueError(
            f"MES 报表制造单元({mes_unit})与输入工单({order_no})不一致")

    fail_by_proc = defaultdict(Counter)
    fail_sn_by_proc = defaultdict(lambda: defaultdict(set))
    for ff in files.get("fail_files", []):
        try:
            d = parse_fail_detail(ff)
            for p, cnt in d["by_proc"].items():
                for k, v in cnt.items():
                    fail_by_proc[p][k] += v
            for p, sn_map in d["sn_phen_by_proc"].items():
                for sn, phen_list in sn_map.items():
                    fail_sn_by_proc[p][sn].update(phen_list)
        except Exception:
            continue

    info = product_map.get(product_code)
    if info is None:
        raise ValueError(
            f"料号 {product_code} 未在料号映射中登记，请先在界面新增映射")
    spec     = info.get("规格", "")
    particle = info.get("颗粒料号", "")
    pcb      = info.get("PCB料号", "")

    proc_list = []
    if rate["mt"]:
        proc_list.append(("MT", rate["mt"]))
    if rate["mt2"]:
        proc_list.append(("MT2", rate["mt2"]))
    if not proc_list:
        proc_list.append(("MT", {"input": 0, "fail": 0}))

    order_out = strip_order_suffix(order_no)
    order_prefix = order_out[:2].upper()
    n_proc = len(proc_list)

    ext_in, ext_fail, ext_rate = _ext_smt_cells(rate.get("ext"))
    smt_in, smt_fail, smt_rate = _ext_smt_cells(rate.get("smt"))
    ext_note = rate.get("ext_note", "")

    rows = []
    for idx, (proc, pdata) in enumerate(proc_list):
        mes_proc = mes["by_proc"].get(proc, {})

        fault = {k: 0 for k in MES_FAULT_TYPES}
        for k, v in mes_proc.get("fault_counts", {}).items():
            fault[k] = fault.get(k, 0) + v

        phen_counter = fail_by_proc.get(proc, Counter())
        phen = {k: 0 for k in FAIL_PHENOMENON_TYPES}
        for k, v in phen_counter.items():
            phen[k] = phen.get(k, 0) + v
        blank = phen_counter.get("空白", 0)

        detected_total = sum(fault.values()) + sum(phen.values()) + blank

        mt_input = pdata["input"]
        mt_fail  = pdata["fail"]
        total_fault = mt_fail if mt_fail > 0 else detected_total

        unknown_count = max(0, total_fault - detected_total)
        final_blank = blank + unknown_count

        scd = fault.get("SCD", 0)
        scd_ratio = f"{scd / total_fault * 100:.2f}%" if total_fault else ""

        pass_cnt = max(mt_input - mt_fail, 0)
        mt_yield = f"{pass_cnt / mt_input * 100:.2f}%" if mt_input else ""

        mes_sn_modes = {sn: set(modes)
                        for sn, modes in mes_proc.get("sn_modes", {}).items()}
        fail_sn = fail_sn_by_proc.get(proc, {})

        all_sns = set(mes_sn_modes) | set(fail_sn)
        remark_items = []
        for sn in sorted(all_sns):
            types = set()
            types.update(mes_sn_modes.get(sn, set()))
            types.update(fail_sn.get(sn, set()))
            if len(types) >= 2:
                remark_items.append(f"SN={sn}:{'/'.join(sorted(types))}")
        remark = "; ".join(remark_items)

        # ★ MT 行备注追加 T-EXT 修正说明
        final_remark = remark
        if idx == 0 and ext_note:
            final_remark = (f"{remark}; {ext_note}" if remark else ext_note)

        condition = mes["condition_by_proc"].get(proc, "")

        row = {
            "日期": date_str, "周期": "",
            "规格": spec, "料号": product_code,
            "颗粒料号": particle, "PCB 料号": pcb,
            "工单": order_out,
            "测试条件": condition,
            "ET投入数": rate["et_input"] if idx == 0 else "",
            "ET不良数": rate["et_fail_total"] if idx == 0 else "",
            "工序": proc,
            "MT投入数": mt_input,
            "PASS数量": pass_cnt,
            "MT良率": mt_yield,
            "FAIL数量（P22）": mt_fail,
            "故障类型总和": total_fault,
            "SCD占比": scd_ratio,
            **{k: phen.get(k, 0) for k in FAIL_PHENOMENON_TYPES},
            **{k: fault.get(k, 0) for k in MES_FAULT_TYPES},
            "空白": final_blank,
            "T-EXT投入数": ext_in if idx == 0 else "",
            "T-EXT FAIL数": ext_fail if idx == 0 else "",
            "T-EXT 一次通过率": ext_rate if idx == 0 else "",
            "T-SMT投入数": smt_in if idx == 0 else "",
            "T-SMT FAIL数": smt_fail if idx == 0 else "",
            "T-SMT 一次通过率": smt_rate if idx == 0 else "",
            "总投入": "", "良品": "", "出货率": "",
            "备注": final_remark,
            "_merge_span": n_proc if idx == 0 else 0,
            "_order_no": order_out,
            "_order_prefix": order_prefix,
            "_et_input": rate["et_input"],
            "_last_pass": pass_cnt,
        }
        rows.append(row)

    if rows:
        rows[0]["_debug_multi_cond"] = mes.get("condition_multi", {})
        if ext_note:
            rows[0]["_debug_ext_note"] = ext_note
    return rows
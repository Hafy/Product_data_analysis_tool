# utils/yield_mapping.py
"""良率统计常量（映射表在 product_map_store）"""

MES_FAULT_TYPES = [
    "SCD", "DIFF_DEV", "MCD_BANK", "MCD_SC", "MCD_DEV",
    "MCD_COL", "CONTACT", "MCD_ROW", "SGE", "SGBE", "WRONG", "DEVE",
]
FAIL_PHENOMENON_TYPES = ["不开机", "Hang机", "温度错误", "SKIP", "UCE"]
MT_AUTO_FAIL_KEYWORD = "MT自动测试不良"

MAIN_HEADERS = [
    "日期", "周期", "规格", "料号", "颗粒料号", "PCB 料号", "工单",
    "测试条件", "ET投入数", "ET不良数", "工序",
    "MT投入数", "PASS数量", "MT良率", "FAIL数量（P22）", "故障类型总和",
]

FAULT_SUB_HEADERS = (
    ["SCD占比", "不开机", "Hang机", "温度错误", "SKIP", "UCE"]
    + MES_FAULT_TYPES
    + ["空白"]
)

# ★ 新增：T-EXT / T-SMT 6 列（在"空白"之后、"总投入"之前）
EXT_SMT_HEADERS = [
    "T-EXT投入数", "T-EXT FAIL数", "T-EXT 一次通过率",
    "T-SMT投入数", "T-SMT FAIL数", "T-SMT 一次通过率",
]

TAIL_HEADERS = ["总投入", "良品", "出货率", "备注"]

ROW_KEYS = MAIN_HEADERS + FAULT_SUB_HEADERS + EXT_SMT_HEADERS + TAIL_HEADERS

FAULT_ALIAS = {
    "MCDBANK": "MCD_BANK", "MCDSC": "MCD_SC", "MCDDEV": "MCD_DEV",
    "MCDCOL": "MCD_COL", "MCDROW": "MCD_ROW", "DIFFDEV": "DIFF_DEV",
}


def normalize_fault(val) -> str:
    if val is None:
        return "空白"
    s = str(val).strip().upper().replace(" ", "").replace("-", "_")
    if not s:
        return "空白"
    return FAULT_ALIAS.get(s, s)
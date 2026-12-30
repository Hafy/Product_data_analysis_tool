# parsers/rmt_parser.py
import re
import pandas as pd
from pathlib import Path

RMT_COLUMNS = [
    'BMC IP', 'BIOS Version', 'MPN', 'RCD', 'PMIC', 'Date Code',
    'SN', 'DIMM(Physical)', 'DIMM(Logical)',
    'RxDly-', 'RxDly+', 'RxVrf-', 'RxVrf+',
    'TxDly-', 'TxDly+', 'TxVrf-', 'TxVrf+'
]


def is_uppercase_mpn(text: str) -> bool:
    """判断文本是否像全大写 MPN"""
    has_letter = bool(re.search(r'[A-Za-z]', text))
    has_lower = bool(re.search(r'[a-z]', text))
    return has_letter and not has_lower


def parse_rmt_log(file_path: Path, bios_version: str, log_callback=None):
    def log(msg):
        if log_callback:
            log_callback(msg)
        else:
            print(msg)

    content = file_path.read_text(encoding='utf-8', errors='ignore')
    bmc_ip_raw = file_path.stem.split('_')[0] if '_' in file_path.stem else file_path.stem
    bmc_ip = bmc_ip_raw.replace('-', '.')
    log(f"📄 开始解析文件: {file_path.name}, BMC IP={bmc_ip}")

    dimm_info_match = re.search(
        r'\[Display Dimm Info\] Start(.*?)\[Display Dimm Info\]\.\.\.End',
        content, re.DOTALL
    )
    if not dimm_info_match:
        log("⚠️ 未找到 [Display Dimm Info] 块")
        return pd.DataFrame(columns=RMT_COLUMNS)

    dimm_info_text = dimm_info_match.group(1)
    socket_blocks = re.split(r'\| Socket \d+ \|', dimm_info_text)
    physical_props = {}
    socket_channel_to_dimm = {}   # ★ (socket, channel) → 物理 DIMM 编号（3位）

    for socket_idx, block in enumerate(socket_blocks[1:], start=0):
        log(f"  📌 处理 Socket {socket_idx}")

        raw_lines = [line.strip() for line in block.splitlines()
                     if line.strip().startswith('|')]
        if not raw_lines:
            continue

        # 找 Physical 行
        physical_line = None
        for line in reversed(raw_lines):
            if 'Physical' in line:
                physical_line = line
                break
        if not physical_line:
            continue

        dimm_ids = re.findall(r'DIMM\s*(\d{3})', physical_line)
        num_dimms = len(dimm_ids)
        log(f"      Socket {socket_idx} 有 {num_dimms} 个 DIMM: {dimm_ids}")
        if num_dimms == 0:
            continue

        # ★ 关键：记录 (socket, channel) → 物理 DIMM 编号
        # Physical 行列顺序 = Channel 0 ~ Channel 7
        for cnum, did in enumerate(dimm_ids):
            socket_channel_to_dimm[(str(socket_idx), str(cnum))] = did

        channels = [{} for _ in range(num_dimms)]

        # 1. 找 SN 行
        sn_line = None
        for line in raw_lines:
            parts = [p.strip() for p in line.split('|')][1:-1]
            if len(parts) < 2:
                continue
            if any(re.match(r'^[0-9a-fA-F]{16,24}$', cell)
                   for cell in parts[1:num_dimms + 1]):
                sn_line = line
                break

        # 2. 找 MPN 行（SN 之上，全大写特征）
        mpn_line = None
        if sn_line:
            sn_idx = raw_lines.index(sn_line)
            for i in range(sn_idx - 1, -1, -1):
                prev_parts = [p.strip() for p in raw_lines[i].split('|')][1:-1]
                if len(prev_parts) < 2:
                    continue
                if any(is_uppercase_mpn(cell)
                       for cell in prev_parts[1:num_dimms + 1]):
                    mpn_line = raw_lines[i]
                    break

        # 解析 MPN
        if mpn_line:
            mpn_parts = [p.strip() for p in mpn_line.split('|')][1:-1]
            for i in range(num_dimms):
                if len(mpn_parts) > i + 1:
                    channels[i]['MPN'] = mpn_parts[i + 1].strip()
            log(f"      MPN 行: {[ch.get('MPN', '') for ch in channels]}")
        else:
            log(f"      ⚠️ Socket {socket_idx} 无法定位 MPN 行")

        # 解析 SN
        if sn_line:
            sn_parts = [p.strip() for p in sn_line.split('|')][1:-1]
            for i in range(num_dimms):
                if len(sn_parts) > i + 1:
                    channels[i]['SN'] = sn_parts[i + 1].strip()
            log(f"      SN 行: {[ch.get('SN', '') for ch in channels]}")
        else:
            log(f"      ⚠️ Socket {socket_idx} 无法定位 SN 行")

        # 解析 RCD / PMIC / Date Code
        for line in raw_lines:
            parts = [p.strip() for p in line.split('|')][1:-1]
            if len(parts) < 1 + num_dimms:
                continue

            # 取 8 个 channel 的值（parts[0] 是 Slot 列，parts[1..num_dimms] 是 Channel 0~7）
            row_vals = parts[1:num_dimms + 1]

            if any('RCD' in v.upper() for v in row_vals):
                for i in range(num_dimms):
                    v = row_vals[i]
                    channels[i]['RCD'] = v.split(':')[-1].strip() if ':' in v else ''
            elif any('PMIC' in v.upper() for v in row_vals):
                for i in range(num_dimms):
                    v = row_vals[i]
                    channels[i]['PMIC'] = v.split(':')[-1].strip() if ':' in v else ''
            elif any(v.lower().startswith('ww') and '20' in v for v in row_vals):
                for i in range(num_dimms):
                    channels[i]['Date Code'] = row_vals[i]

        # 组装 physical_props
        for i, dimm_num in enumerate(dimm_ids):
            if i < num_dimms:
                key = f"DIMM{dimm_num}"
                mpn = channels[i].get('MPN', '')
                rcd = channels[i].get('RCD', '')
                if ('NO DIMM' in mpn.upper()) or ('NO DIMM' in rcd.upper()) \
                        or (mpn == '' and rcd == ''):
                    continue
                physical_props[key] = {
                    'Physical': key,
                    'MPN': mpn,
                    'RCD': channels[i].get('RCD', ''),
                    'PMIC': channels[i].get('PMIC', ''),
                    'Date Code': channels[i].get('Date Code', ''),
                    'SN': channels[i].get('SN', ''),
                }
                log(f"          → {key}: MPN={physical_props[key]['MPN']}, "
                    f"SN={physical_props[key]['SN']}")

    # ---------- 解析 RMT 测试数据 ----------
    # ★ 按「同类型标题之间」切块，避免被 +++ CPU-RCD 等截断
    title_pat = re.compile(r'\+\+\+ SOC-DRAM Level DX Margin Test \+\+\+')
    title_matches = list(title_pat.finditer(content))
    block_texts = []
    for i, m in enumerate(title_matches):
        start = m.end()
        end = title_matches[i + 1].start() if i + 1 < len(title_matches) else len(content)
        block_texts.append(content[start:end])

    data_pattern = re.compile(
        r'(S\d+\.C\d+\.SC\d+\.D\d+\.R\d+):\s+'
        r'([-]?\d+)\s+([-]?\d+)\s+([-]?\d+)\s+([-]?\d+)\s+'
        r'([-]?\d+)\s+([-]?\d+)\s+([-]?\d+)\s+([-]?\d+)'
    )

    rows = []
    for block_text in block_texts:
        data_lines = data_pattern.findall(block_text)
        if not data_lines:
            continue
        for match in data_lines:
            logical_id = match[0]                     # S0.C2.SC0.D0.R0
            m = re.match(r'S(\d+)\.C(\d+)\.', logical_id)
            if not m:
                continue
            skt, ch = m.group(1), m.group(2)
            phys_num = socket_channel_to_dimm.get((skt, ch), "")
            if not phys_num:
                continue
            key = f"DIMM{phys_num}"
            props = physical_props.get(key, {})
            if not props:
                # 该 S/C 对应槽位无 DIMM（NO DIMM），跳过
                continue

            vals = list(map(int, match[1:]))
            row = {
                'BMC IP': bmc_ip,
                'BIOS Version': bios_version,
                'MPN': props.get('MPN', ''),
                'RCD': props.get('RCD', ''),
                'PMIC': props.get('PMIC', ''),
                'Date Code': props.get('Date Code', ''),
                'SN': props.get('SN', ''),
                'DIMM(Physical)': props.get('Physical', key),
                'DIMM(Logical)': logical_id,
                'RxDly-': vals[0], 'RxDly+': vals[1],
                'RxVrf-': vals[2], 'RxVrf+': vals[3],
                'TxDly-': vals[4], 'TxDly+': vals[5],
                'TxVrf-': vals[6], 'TxVrf+': vals[7],
            }
            rows.append(row)

    if not rows:
        return pd.DataFrame(columns=RMT_COLUMNS)

    return pd.DataFrame(rows, columns=RMT_COLUMNS)
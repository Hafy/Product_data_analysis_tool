# gui/yield_stats_page.py
from pathlib import Path
from datetime import datetime
from utils.path_utils import get_app_dir
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLineEdit,
    QPushButton, QLabel, QTextEdit, QMessageBox, QDateEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QFormLayout, QSplitter, QFileDialog, QGridLayout, QComboBox, QCheckBox
)
from PySide6.QtCore import QThread, Signal, Qt, QDate
from PySide6.QtGui import QTextCharFormat

from parsers.yield_stats_parser import locate_order_files, build_order_rows
from utils.yield_stats_excel import (
    order_exists, append_order_rows, get_or_create_output,
)
from utils.product_map_store import load_map, add_or_update, delete
from utils.app_config import get_data_dir, set_data_dir
from utils.log_highlight import append_highlighted


class YieldStatsWorker(QThread):
    log_msg = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, data_dir, order_no, product_code,
                 order_date, product_map, is_new_order=False):
        super().__init__()
        self.data_dir = Path(data_dir)
        self.order_no = order_no.strip()
        self.product_code = product_code.strip()
        self.order_date = order_date
        self.product_map = product_map
        self.is_new_order = is_new_order

    def run(self):
        ok, msg = False, ""
        try:
            if self.product_code not in self.product_map:
                raise ValueError(
                    f"料号 {self.product_code} 不在映射中，请先新增映射")

            self.log_msg.emit(f"🔍 扫描工单文件夹: {self.order_no}")
            files = locate_order_files(self.data_dir,
                                       self.product_code, self.order_no)
            self.log_msg.emit(f"   📂 工单文件夹: {files['order_dir']}")
            self.log_msg.emit(
                f"   ✅ 日期={files['date']} "
                f"Fail明细文件数={len(files['fail_files'])}")

            template_path = self.data_dir / "生产出货模板.xlsx"

            # ★ 先找基准文件做表头校验（此时还没建今天的文件）
            from utils.yield_stats_excel import (
                resolve_base_for_header_check, check_sheet_header)
            base = resolve_base_for_header_check(self.data_dir, template_path)
            if base:
                check_sheet_header(base, self.product_code,
                                   template_path,
                                   log_callback=self.log_msg.emit)

            # ★ 校验通过后才取/建今天的输出文件
            output_path = get_or_create_output(self.data_dir, template_path)
            self.log_msg.emit(f"📁 输出文件: {output_path}")

            if order_exists(output_path, self.product_code, self.order_no):
                raise ValueError(
                    f"料号 {self.product_code} 的工单 "
                    f"{self.order_no} 已存在，不可重复新增")

            self.log_msg.emit("📊 正在汇总工单数据...")
            rows = build_order_rows(self.order_no, self.order_date,
                                    self.product_code, files, self.product_map)

            if rows and rows[0].get("_debug_ext_note"):
                self.log_msg.emit(
                f"   ⚠️ {rows[0]['_debug_ext_note']}")

            multi = rows[0].get("_debug_multi_cond", {}) if rows else {}
            for proc, conds in multi.items():
                main_cond = ""
                for r in rows:
                    if r["工序"] == proc:
                        main_cond = r["测试条件"]
                        break
                self.log_msg.emit(
                    f"   ⚠️ {proc} 发现多种测试条件，主值={main_cond}，"
                    f"全部={conds}")

            for r in rows:
                proc = r["工序"]
                if proc == "MT":
                    self.log_msg.emit(
                        f"   [MT] ET投入={r['ET投入数']} "
                        f"ET不良={r['ET不良数']} "
                        f"MT投入={r['MT投入数']} "
                        f"MT不良(P22)={r['FAIL数量（P22）']} "
                        f"MT良率={r['MT良率']} "
                        f"故障总和={r['故障类型总和']}")
                else:
                    self.log_msg.emit(
                        f"   [{proc}] {proc}投入={r['MT投入数']} "
                        f"{proc}不良(P22)={r['FAIL数量（P22）']} "
                        f"{proc}良率={r['MT良率']} "
                        f"故障总和={r['故障类型总和']}")
                
                if r["备注"]:
                    self.log_msg.emit(f"      📝 跨类型SN备注: {r['备注']}")
                else:
                    self.log_msg.emit(f"      （无跨类型SN备注）")

            append_order_rows(output_path, self.product_code, rows,
                    is_new_order=self.is_new_order,
                    template_path=template_path,
                    log_callback=self.log_msg.emit)
            self.log_msg.emit(f"✅ 已写入 sheet「{self.product_code}」")
            self.log_msg.emit(f"📁 输出: {output_path}")
            ok, msg = True, (f"工单 {self.order_no} 已成功新增"
                             f"（{len(rows)} 行）\n{output_path}")
        except Exception as e:
            self.log_msg.emit(f"❌ {e}")
            ok, msg = False, str(e)
        finally:
            self.finished.emit(ok, msg)


class YieldStatsPage(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.task_running = False
        self.data_dir = get_data_dir()
        self.product_map = load_map()
        self._log_file = None          # ★ 新增
        self._init_log_file()          # ★ 新增
        self.setup_ui()
        self.refresh_map_table()
        self._refresh_dir_label()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        dir_row = QHBoxLayout()
        self.dir_label = QLabel("数据目录:")
        self.dir_label.setStyleSheet("color: #555; font-size: 12px;")
        self.dir_btn = QPushButton("浏览...")
        self.dir_btn.clicked.connect(self.prompt_select_dir)
        dir_row.addWidget(self.dir_label, 1)
        dir_row.addWidget(self.dir_btn)
        layout.addLayout(dir_row)

        splitter = QSplitter(Qt.Horizontal)

        # 左：新增工单
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)

        ig = QGroupBox("新增工单良率统计")
        form = QFormLayout()
        self.order_input = QLineEdit()
        self.order_input.setPlaceholderText("工单号，如 RSMT26A217Z（不带后缀）")

        self.product_input = QComboBox()
        self.product_input.setEditable(True)
        self.product_input.lineEdit().setPlaceholderText("选择或输入料号")

        self.date_input = QDateEdit()
        self.date_input.setCalendarPopup(True)
        self.date_input.setDisplayFormat("yyyy-MM-dd")
        self.date_input.setDate(QDate.currentDate())
        form.addRow("工单号:", self.order_input)
        form.addRow("料号:", self.product_input)
        form.addRow("建立日期:", self.date_input)


        self.add_btn = QPushButton("➕ 新增工单良率统计")
        self.add_btn.clicked.connect(self.start_task)
        self.add_btn.setStyleSheet("font-size: 14px; padding: 8px;")
        form.addRow(self.add_btn)
        ig.setLayout(form)
        ll.addWidget(ig)

        self.tip_label = QLabel()
        self.tip_label.setStyleSheet("color: #909399; font-size: 11px;")
        self.tip_label.setWordWrap(True)
        ll.addWidget(self.tip_label)
        ll.addStretch()

        # 右：映射管理
        right = QWidget()
        right.setMinimumWidth(480)
        right.setMaximumWidth(620)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)

        mg = QGroupBox("料号映射管理")
        mg.setStyleSheet("QGroupBox { margin-top: 6px; } "
                         "QGroupBox::title { subcontrol-origin: margin; "
                         "left: 8px; padding: 0 4px; }")
        ml = QVBoxLayout()
        ml.setContentsMargins(6, 6, 6, 6)
        ml.setSpacing(6)

        self.map_table = QTableWidget(0, 4)
        self.map_table.setHorizontalHeaderLabels(
            ["料号", "规格", "颗粒料号", "PCB料号"])
        hh = self.map_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        self.map_table.setColumnWidth(0, 110)
        self.map_table.setColumnWidth(1, 150)
        self.map_table.setColumnWidth(2, 140)
        self.map_table.setColumnWidth(3, 110)
        self.map_table.verticalHeader().setDefaultSectionSize(24)
        self.map_table.setMaximumHeight(260)
        self.map_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.map_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.map_table.itemSelectionChanged.connect(self.on_map_row_selected)
        ml.addWidget(self.map_table)

        ef = QGridLayout()
        self.map_code = QLineEdit();     self.map_code.setPlaceholderText("料号")
        self.map_spec = QLineEdit();     self.map_spec.setPlaceholderText("规格")
        self.map_particle = QLineEdit(); self.map_particle.setPlaceholderText("颗粒料号")
        self.map_pcb = QLineEdit();      self.map_pcb.setPlaceholderText("PCB料号")
        for w in (self.map_code, self.map_spec,
                  self.map_particle, self.map_pcb):
            w.setMinimumWidth(120)
        ef.addWidget(self.map_code, 0, 0)
        ef.addWidget(self.map_spec, 0, 1)
        ef.addWidget(self.map_particle, 1, 0)
        ef.addWidget(self.map_pcb, 1, 1)
        ml.addLayout(ef)

        br = QGridLayout()
        self.b_save = QPushButton("新增/保存"); self.b_save.clicked.connect(self.on_map_add)
        self.b_del  = QPushButton("删除选中"); self.b_del.clicked.connect(self.on_map_delete)
        self.b_clr  = QPushButton("清空表单"); self.b_clr.clicked.connect(self.clear_map_form)
        self.b_rl   = QPushButton("重新加载"); self.b_rl.clicked.connect(self.reload_map)
        br.addWidget(self.b_save, 0, 0)
        br.addWidget(self.b_del,  0, 1)
        br.addWidget(self.b_clr,  1, 0)
        br.addWidget(self.b_rl,   1, 1)
        ml.addLayout(br)

        mg.setLayout(ml)
        rl.addWidget(mg)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([560, 520])

        layout.addWidget(splitter, 1)

        # 日志
        lg = QGroupBox("运行日志")
        lgl = QVBoxLayout()
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFontFamily("Consolas")
        self.log_text.setStyleSheet(
            "background-color: #1e1e1e; color: #d4d4d4; font-size: 11px;")
        lgl.addWidget(self.log_text)
        cb = QPushButton("清空日志")
        cb.clicked.connect(self.log_text.clear)
        lgl.addWidget(cb, alignment=Qt.AlignRight)
        lg.setLayout(lgl)
        layout.addWidget(lg, 1)

    def _refresh_dir_label(self):
        self.dir_label.setText(f"数据目录: {self.data_dir}")
        self.tip_label.setText(
            "💡 源文件请放在数据目录下以工单号命名的子文件夹内，例如：\n"
            f"   {self.data_dir}\\RSMT26A217Z\\")

    def prompt_select_dir(self):
        start = str(self.data_dir) if self.data_dir else ""
        path = QFileDialog.getExistingDirectory(
            self, "选择数据目录（存放工单文件夹与输出）", start)
        if path:
            self.data_dir = Path(path)
            set_data_dir(self.data_dir)
            self._refresh_dir_label()
            self.product_map = load_map()
            self.refresh_map_table()
            QMessageBox.information(
                self, "已设置", f"数据目录已设置为：\n{self.data_dir}")

    # ---------- 映射 ----------
    def refresh_map_table(self):
        self.map_table.setRowCount(0)
        for code, info in sorted(self.product_map.items()):
            r = self.map_table.rowCount()
            self.map_table.insertRow(r)
            self.map_table.setItem(r, 0, QTableWidgetItem(code))
            self.map_table.setItem(r, 1, QTableWidgetItem(info.get("规格", "")))
            self.map_table.setItem(r, 2, QTableWidgetItem(info.get("颗粒料号", "")))
            self.map_table.setItem(r, 3, QTableWidgetItem(info.get("PCB料号", "")))
        # 同步刷新料号下拉
        self._refresh_product_combo()

    def _refresh_product_combo(self):
        cur = self.product_input.currentText()
        self.product_input.blockSignals(True)
        self.product_input.clear()
        for code in sorted(self.product_map.keys()):
            self.product_input.addItem(code)
        if cur:
            idx = self.product_input.findText(cur)
            if idx >= 0:
                self.product_input.setCurrentIndex(idx)
            else:
                self.product_input.setEditText(cur)
        self.product_input.blockSignals(False)

    def on_map_row_selected(self):
        rows = self.map_table.selectionModel().selectedRows()
        if not rows:
            return
        r = rows[0].row()
        self.map_code.setText(self.map_table.item(r, 0).text())
        self.map_spec.setText(self.map_table.item(r, 1).text())
        self.map_particle.setText(self.map_table.item(r, 2).text())
        self.map_pcb.setText(self.map_table.item(r, 3).text())

    def on_map_add(self):
        code = self.map_code.text().strip()
        if not code:
            QMessageBox.warning(self, "提示", "料号不能为空")
            return
        try:
            add_or_update(self.product_map, code,
                          self.map_spec.text(), self.map_particle.text(),
                          self.map_pcb.text())
            self.refresh_map_table()
            self.clear_map_form()
            QMessageBox.information(self, "成功", f"料号 {code} 已保存")
        except Exception as e:
            QMessageBox.critical(self, "失败", str(e))

    def on_map_delete(self):
        code = self.map_code.text().strip()
        if not code:
            QMessageBox.warning(self, "提示", "请先选中一行或填写料号")
            return
        if QMessageBox.question(self, "确认", f"确定删除料号 {code} 的映射？") \
                != QMessageBox.Yes:
            return
        delete(self.product_map, code)
        self.refresh_map_table()
        self.clear_map_form()

    def clear_map_form(self):
        for w in (self.map_code, self.map_spec, self.map_particle, self.map_pcb):
            w.clear()

    def reload_map(self):
        self.product_map = load_map()
        self.refresh_map_table()

    # ---------- 新增工单 ----------
    def start_task(self):
        if self.task_running:
            QMessageBox.warning(self, "提示", "任务正在运行")
            return
        if not self.ensure_data_dir():
            QMessageBox.warning(self, "提示", "未选择数据目录，无法开始")
            return
        order = self.order_input.text().strip()
        product = self.product_input.currentText().strip()
        if not order or not product:
            QMessageBox.warning(self, "提示", "请填写工单号和料号")
            return

        import re
        if re.search(r"-\d+$", order):
            QMessageBox.warning(
                self, "提示",
                f"工单号请勿带后缀（如 -1），请输入原始工单号，例如：\n"
                f"{re.sub(r'-\\d+$', '', order)}")
            return

        if product not in self.product_map:
            QMessageBox.warning(self, "提示",
                                f"料号 {product} 不在映射中，请先在右侧新增")
            return

        # 输出文件占用检查
        try:
            latest_out = None
            for f in self.data_dir.iterdir():
                if f.is_file() and f.name.startswith("生产出货") \
                        and f.suffix == ".xlsx" and "模板" not in f.name:
                    latest_out = f
            if latest_out and latest_out.exists():
                with open(latest_out, "a+b"):
                    pass
        except PermissionError:
            QMessageBox.warning(
                self, "提示",
                "生产出货表格正被其他程序（如 Excel）打开，请关闭后重试")
            return
        except Exception:
            pass

        d = self.date_input.date()
        order_date = f"{d.year()}-{d.month():02d}-{d.day():02d}"

        self.task_running = True
        self.add_btn.setEnabled(False)
        self.log_text.clear()
        self.log_text.setCurrentCharFormat(QTextCharFormat())
        append_highlighted(self.log_text, "=" * 60)
        append_highlighted(
            self.log_text,
            f"🚀 新增工单良率统计 - {datetime.now():%Y-%m-%d %H:%M:%S}")
        append_highlighted(
            self.log_text,
            f"📌 工单={order}  料号={product}  日期={order_date}")
        append_highlighted(self.log_text, f"📁 数据目录={self.data_dir}")
        append_highlighted(self.log_text, "=" * 60)

        is_new_order = False
        self.worker = YieldStatsWorker(
            self.data_dir, order, product, order_date, self.product_map, is_new_order)
        self.worker.log_msg.connect(self.append_log)
        self.worker.finished.connect(self.task_finished)
        self.worker.start()

    def task_finished(self, ok, msg):
        self.task_running = False
        self.add_btn.setEnabled(True)
        if ok:
            QMessageBox.information(self, "完成", msg)
        else:
            QMessageBox.critical(self, "失败", msg)

    def _init_log_file(self):
        """良率统计专用日志：每次软件启动建一个新文件，直到关闭都写它"""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = get_app_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self._log_file = log_dir / f"良率统计_{ts}.log"
        try:
            self._log_file.write_text(
                f"===== 良率统计日志 {datetime.now():%Y-%m-%d %H:%M:%S} =====\n",
                encoding="utf-8")
        except Exception:
            pass

    def append_log(self, msg):
        append_highlighted(self.log_text, msg)
        if self._log_file:
            try:
                with open(self._log_file, "a", encoding="utf-8") as f:
                    f.write(f"[{datetime.now():%H:%M:%S}] {msg}\n")
            except Exception:
                pass

    def ensure_data_dir(self):
        """确保有数据目录；没有就弹窗让用户选。返回 True 表示可用"""
        if self.data_dir and self.data_dir.exists():
            return True
        QMessageBox.information(
            self, "请选择数据目录",
            "尚未设置数据目录。\n\n接下来请选择用于存放工单文件夹"
            "和生成生产出货表格的目录。")
        start = str(self.data_dir) if self.data_dir else ""
        path = QFileDialog.getExistingDirectory(
            self, "选择数据目录", start)
        if not path:
            return False
        self.data_dir = Path(path)
        set_data_dir(self.data_dir)
        self._refresh_dir_label()
        return True
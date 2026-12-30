# gui/main_window.py
import sys
from pathlib import Path
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QToolBar, QStackedWidget, QMenu,
    QGraphicsDropShadowEffect, QFrame,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap, QFont, QAction, QColor
from utils.path_utils import get_resource_path
from gui.rmt_page import RmtPage
from gui.rmt_compare_page import RmtComparePage
from gui.profile_page import ProfilePage
from gui.profile_compare_page import ProfileComparePage
from gui.error_summary_page import ErrorSummaryPage
from gui.time_summary_page import TimeSummaryPage
from gui.rmt_ch_page import RmtChPage
from gui.yield_stats_page import YieldStatsPage


class FuncCard(QPushButton):
    """功能卡片：图标 + 标题 + 副标题，hover 浮起"""
    def __init__(self, icon_text: str, title: str, subtitle: str,
                 color: str, parent=None):
        super().__init__(parent)
        self.setMinimumSize(220, 130)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"""
            QPushButton {{
                background: white;
                border: 1px solid #e4e7ed;
                border-radius: 10px;
                text-align: left;
                padding: 0px;
            }}
            QPushButton:hover {{
                border: 1px solid {color};
                background: #fafcff;
            }}
            QPushButton:pressed {{
                background: #f0f5ff;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(6)

        top = QHBoxLayout()
        ic = QLabel(icon_text)
        ic.setStyleSheet(f"font-size: 22px; color: {color};")
        top.addWidget(ic)
        top.addStretch()
        lay.addLayout(top)

        t = QLabel(title)
        t.setStyleSheet("font-size: 15px; font-weight: bold; color: #303133;")
        lay.addWidget(t)

        s = QLabel(subtitle)
        s.setStyleSheet("font-size: 12px; color: #909399;")
        s.setWordWrap(True)
        lay.addWidget(s)

        # 阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(12)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 30))
        self.setGraphicsEffect(shadow)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("产品部数据分析工具")
        self.setMinimumSize(900, 700)
        self.setFont(QFont("Microsoft YaHei", 10))
        self.setStyleSheet("QMainWindow { background: #f0f2f5; }")

        icon_path = get_resource_path("icons/Tigo.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        # ===================== 顶部工具栏：仅 ☰ 菜单 =====================
        toolbar_widget = QWidget()
        toolbar_layout = QHBoxLayout(toolbar_widget)
        toolbar_layout.setContentsMargins(10, 6, 10, 6)
        toolbar_layout.setSpacing(8)

        self.menu_btn = QPushButton("☰ 功能菜单")
        self.menu_btn.setFont(QFont("Microsoft YaHei", 10))
        self.menu_btn.setStyleSheet("""
            QPushButton {
                padding: 6px 14px;
                border: 1px solid #67C23A;
                border-radius: 4px;
                color: #67C23A;
                background: white;
            }
            QPushButton:hover { background: #f0f9eb; }
            QPushButton::menu-indicator { image: none; }
        """)

        self.app_menu = QMenu(self)

        self.act_yield = QAction("📊 良率统计", self)
        self.act_yield.triggered.connect(self.open_yield_page)
        self.app_menu.addAction(self.act_yield)
        self.app_menu.addSeparator()

        self.act_prod = QAction("🏭 量产数据分析", self)
        self.act_prod.triggered.connect(lambda: self.open_stage_page("量产"))
        self.app_menu.addAction(self.act_prod)

        self.act_rd = QAction("🔬 研发数据分析", self)
        self.act_rd.triggered.connect(lambda: self.open_stage_page("研发"))
        self.app_menu.addAction(self.act_rd)
        self.app_menu.addSeparator()

        self.act_single_rmt = QAction("单次RMT", self)
        self.act_single_rmt.triggered.connect(
            lambda: self._goto_key("单次RMT"))
        self.app_menu.addAction(self.act_single_rmt)

        self.act_single_profile = QAction("单次PROFILE", self)
        self.act_single_profile.triggered.connect(
            lambda: self._goto_key("单次PROFILE"))
        self.app_menu.addAction(self.act_single_profile)
        self.app_menu.addSeparator()

        self.act_min = QAction("最小化", self)
        self.act_min.triggered.connect(self.showMinimized)
        self.app_menu.addAction(self.act_min)
        self.act_max = QAction("最大化/还原", self)
        self.act_max.triggered.connect(self._toggle_max)
        self.app_menu.addAction(self.act_max)
        self.act_close = QAction("关闭", self)
        self.act_close.triggered.connect(self.close)
        self.app_menu.addAction(self.act_close)

        self.menu_btn.setMenu(self.app_menu)
        toolbar_layout.addWidget(self.menu_btn)
        toolbar_layout.addStretch()

        tb = QToolBar()
        tb.setMovable(False)
        tb.addWidget(toolbar_widget)
        self.addToolBar(Qt.TopToolBarArea, tb)

        # ===================== 中央堆叠 =====================
        self.stacked = QStackedWidget()
        self.setCentralWidget(self.stacked)

        # 关键：key -> wrapper 映射（stack 里真正的 widget）
        self.wrappers = {}

        # ---- 欢迎页 ----
        self.page_welcome = self._make_welcome()
        self.stacked.addWidget(self.page_welcome)

        # ---- 功能页（先创建原页面）----
        pages = {
            "量产-老化RMT":            RmtComparePage(),
            "量产-老化PROFILE":        ProfileComparePage(),
            "量产-检错信息汇总":        ErrorSummaryPage("量产"),
            "量产-RMT结果分析(CH)":    RmtChPage(),
            "量产-测试时间收集":        TimeSummaryPage("量产"),
            "研发-检错信息汇总":        ErrorSummaryPage("研发"),
            "研发-RMT结果分析(CH)":    RmtChPage(),
            "研发-测试时间收集":        TimeSummaryPage("研发"),
            "单次RMT":                RmtPage(),
            "单次PROFILE":            ProfilePage(),
        }
        for key, page in pages.items():
            wrapper = self._wrap_with_back(page, key)
            self.stacked.addWidget(wrapper)
            self.wrappers[key] = wrapper

        # ---- 良率统计（独立，无返回栏）----
        self.page_yield_stats = YieldStatsPage()
        self.stacked.addWidget(self.page_yield_stats)

        # ---- 阶段 hub（在功能页之后创建）----
        self.page_prod_hub = self._make_stage_hub("量产")
        self.page_rd_hub = self._make_stage_hub("研发")
        self.stacked.addWidget(self.page_prod_hub)
        self.stacked.addWidget(self.page_rd_hub)

        self.stacked.setCurrentWidget(self.page_welcome)
        self.statusBar().showMessage("请从左上角「☰ 功能菜单」选择功能")

    # ===================== 欢迎页 =====================
    def _make_welcome(self):
        welcome = QWidget()
        layout = QVBoxLayout(welcome)
        layout.setAlignment(Qt.AlignCenter)
        img_path = get_resource_path("icons/Kimtigo.png")
        if img_path.exists():
            pixmap = QPixmap(str(img_path))
            if pixmap.width() > 800 or pixmap.height() > 600:
                pixmap = pixmap.scaled(800, 600, Qt.KeepAspectRatio,
                                       Qt.SmoothTransformation)
            img_label = QLabel()
            img_label.setPixmap(pixmap)
            img_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(img_label)
        else:
            label = QLabel("欢迎使用产品部数据分析工具\n\n"
                           "请从左上角「☰ 功能菜单」选择功能")
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet("font-size: 20px; color: #555; padding: 100px;")
            layout.addWidget(label)
        return welcome

    # ===================== 阶段 hub（卡片式）=====================
    def _make_stage_hub(self, stage_name: str):
        if stage_name == "量产":
            cards = [
                ("⚙️", "老化RMT", "两轮RMT对比，输出差值统计",
                 "量产-老化RMT", "#409EFF"),
                ("📈", "老化PROFILE", "两轮Profile对比，输出偏离百分比",
                 "量产-老化PROFILE", "#409EFF"),
                ("⚠️", "检错信息汇总", "扫描ORT目录，汇总检错xlsx",
                 "量产-检错信息汇总", "#E6A23C"),
                ("📊", "RMT结果分析(CH)", "按CH通道汇总T0/结束时刻差值",
                 "量产-RMT结果分析(CH)", "#E6A23C"),
                ("⏱️", "测试时间收集", "汇总各工单测试时长",
                 "量产-测试时间收集", "#67C23A"),
            ]
        else:
            cards = [
                ("⚠️", "检错信息汇总", "扫描ORT目录，汇总检错xlsx",
                 "研发-检错信息汇总", "#E6A23C"),
                ("📊", "RMT结果分析(CH)", "按CH通道汇总T0/结束时刻差值",
                 "研发-RMT结果分析(CH)", "#E6A23C"),
                ("⏱️", "测试时间收集", "汇总各工单测试时长",
                 "研发-测试时间收集", "#67C23A"),
            ]

        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(40, 30, 40, 30)
        outer.setSpacing(24)

        # 标题
        title = QLabel(f"{stage_name}数据分析")
        title.setStyleSheet("font-size: 24px; font-weight: bold; color: #303133;")
        outer.addWidget(title)

        subtitle = QLabel("请选择要执行的功能")
        subtitle.setStyleSheet("font-size: 13px; color: #909399;")
        outer.addWidget(subtitle)

        # 卡片网格
        grid_wrap = QWidget()
        grid = QGridLayout(grid_wrap)
        grid.setSpacing(18)
        cols = 3
        for i, (icon, name, desc, key, color) in enumerate(cards):
            card = FuncCard(icon, name, desc, color)
            card.clicked.connect(lambda _=False, k=key: self._goto_key(k))
            grid.addWidget(card, i // cols, i % cols)

        outer.addWidget(grid_wrap)
        outer.addStretch()

        # 返回
        back = QPushButton("← 返回首页")
        back.setFixedSize(120, 32)
        back.setStyleSheet("""
            QPushButton {
                border: 1px solid #dcdfe6;
                border-radius: 4px;
                color: #606266;
                background: white;
            }
            QPushButton:hover { border-color: #409EFF; color: #409EFF; }
        """)
        back.clicked.connect(
            lambda: self.stacked.setCurrentWidget(self.page_welcome))
        outer.addWidget(back, alignment=Qt.AlignLeft)
        return page

    # ===================== 返回栏包装 =====================
    def _wrap_with_back(self, content_widget: QWidget, key: str) -> QWidget:
        wrapper = QWidget()
        lay = QVBoxLayout(wrapper)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setStyleSheet(
            "background: #ffffff; border-bottom: 1px solid #e4e7ed;")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(12, 6, 12, 6)

        back_btn = QPushButton("← 返回功能选择")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.setStyleSheet("""
            QPushButton {
                border: none;
                color: #409EFF;
                background: transparent;
                padding: 4px 8px;
                font-size: 13px;
            }
            QPushButton:hover { color: #66b1ff; }
        """)
        back_btn.clicked.connect(lambda: self._back_from_func(key))
        bar_lay.addWidget(back_btn)
        bar_lay.addStretch()

        lay.addWidget(bar)
        lay.addWidget(content_widget, 1)
        return wrapper

    # ===================== 跳转 =====================
    def _goto_key(self, key: str):
        wrapper = self.wrappers.get(key)
        if wrapper is None:
            self.statusBar().showMessage(f"未绑定功能：{key}")
            return
        self.stacked.setCurrentWidget(wrapper)
        self.statusBar().showMessage(f"当前：{key}")

    def _back_from_func(self, key: str):
        if key.startswith("研发"):
            self.stacked.setCurrentWidget(self.page_rd_hub)
            self.statusBar().showMessage("当前：研发数据分析")
        else:
            self.stacked.setCurrentWidget(self.page_prod_hub)
            self.statusBar().showMessage("当前：量产数据分析")

    def open_yield_page(self):
        self.stacked.setCurrentWidget(self.page_yield_stats)
        self.page_yield_stats.ensure_data_dir()   # ★ 进入时检查
        self.statusBar().showMessage("当前：良率统计")

    def open_stage_page(self, stage):
        if stage == "量产":
            self.stacked.setCurrentWidget(self.page_prod_hub)
            self.statusBar().showMessage("当前：量产数据分析")
        else:
            self.stacked.setCurrentWidget(self.page_rd_hub)
            self.statusBar().showMessage("当前：研发数据分析")

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
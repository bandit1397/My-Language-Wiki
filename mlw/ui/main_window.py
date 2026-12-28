from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QSplitter, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

from ..core import hardware, ollama
from . import theme
from .ai import AiRunner
from .common import button, label, language_combo
from .finder import Finder
from .library import Library
from .speech import Speaker
from .pages.dictionary import DictionaryPage
from .pages.documents import DocumentsPage
from .pages.grammar import GrammarPage
from .pages.graph import GraphPage
from .pages.hanja import HanjaPage
from .pages.home import HomePage
from .pages.listening import ListeningPage
from .pages.planned import PlannedPage
from .pages.reading import ReadingPage
from .pages.sentence import SentencePage
from .pages.review import ReviewPage
from .pages.settings import SettingsPage
from .pages.speaking import SpeakingPage
from .pages.stats import StatsPage
from .pages.teacher import TeacherPage
from .pages.vocabulary import VocabularyPage
from .pages.wiki import WikiPage
from .pages.writing import WritingPage

# (이름, 구현 단계, 예정 내용). 단계가 0이면 사용할 수 있는 메뉴
MENU = [
    ("홈", 0, ""),
    ("통합사전", 0, ""),
    ("문장 분석", 0, ""),
    ("문법 백과사전", 0, ""),
    ("한자사전", 0, ""),
    ("독해 학습", 0, ""),
    ("듣기 학습", 0, ""),
    ("말하기 학습", 0, ""),
    ("작문 첨삭", 0, ""),
    ("개인 단어장", 0, ""),
    ("복습 및 시험", 0, ""),
    ("AI 개인 선생님", 0, ""),
    ("나의 지식 Wiki", 0, ""),
    ("자료 등록", 0, ""),
    ("지식 그래프", 0, ""),
    ("학습 통계", 0, ""),
    ("환경설정", 0, ""),
    ("보안 및 백업", 9, "자동 잠금, 암호화 저장, 암호화 백업과 복구"),
]

TICK, AWAY = 15, 120  # 초. 공부 시간을 재는 간격, 이만큼 입력이 없으면 자리를 비운 것으로 본다
NOT_STUDY = ("홈", "환경설정", "학습 통계", "보안 및 백업")


class _StatusSignals(QObject):
    done = Signal(object)


class _StatusTask(QRunnable):
    def __init__(self, port: int, signals: _StatusSignals):
        super().__init__()
        self.port, self.signals = port, signals

    def run(self) -> None:
        self.signals.done.emit(ollama.check_status(self.port))


class MainWindow(QMainWindow):
    def __init__(self, db, dictionary, notice: str = ""):
        super().__init__()
        self.db, self.words, self.notice = db, dictionary, notice
        self.display = theme.Display.from_settings(db.settings())
        self.setWindowTitle("My Language Wiki")
        self.setMinimumSize(900, 600)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1320, available.width() - 40), min(820, available.height() - 60))
        self._build()
        self._shortcuts()
        theme.apply(QApplication.instance(), self.display)
        self._paint_menu()

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.ai_signals = _StatusSignals(self)
        self.ai_signals.done.connect(self._ai_status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_ai)
        self.timer.start(30_000)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._count_time)
        self.clock.start(TICK * 1000)
        self.check_ai()
        self.go("홈")
        self.library.resume_later()
        self.finder.update_later(6000)
        QTimer.singleShot(4000, self.reading, self.reading.prepare_today)

    # ---- 화면 구성 ----------------------------------------------------
    def _build(self) -> None:
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("단어, 뜻, 초성, 병음, 히라가나로 검색 (Ctrl+F)")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMaxLength(200)
        self.search_box.returnPressed.connect(self.run_search)
        self.language = language_combo()
        self.language.setCurrentIndex(max(0, self.language.findData(self.db.settings().get("language", ""))))
        self.language.currentIndexChanged.connect(
            lambda: self.db.set_setting("language", self.language.currentData()))
        self.ai_button = button("로컬 AI: 확인 중", lambda: self.go("환경설정"), "flat")
        self.theme_button = button("", self.toggle_theme, "flat")
        self.theme_button.setToolTip("Ctrl+D")
        self.side_button = button("정보 패널", self.toggle_side, "flat")
        self.side_button.setToolTip("Ctrl+I")

        top = QWidget()
        top.setObjectName("topbar")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(top)
        bar.setContentsMargins(16, 10, 12, 10)
        bar.setSpacing(8)
        brand = QLabel("My Language Wiki")
        brand.setObjectName("brand")
        bar.addWidget(brand)
        bar.addSpacing(16)
        bar.addWidget(self.language)
        bar.addWidget(self.search_box, 1)
        bar.addWidget(button("검색", self.run_search, "primary"))
        for b in (self.ai_button, self.side_button, self.theme_button):
            bar.addWidget(b)

        self.menu = QListWidget()
        self.menu.setObjectName("sidebar")
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, stage, _ in MENU:
            item = QListWidgetItem(name)
            if stage:
                item.setToolTip(f"{stage}단계에서 개발 예정")
            self.menu.addItem(item)
        self.menu.currentRowChanged.connect(self._page_changed)

        self.home = HomePage(self.db, self.words, self.notice)
        self.dictionary = DictionaryPage(self.db, self.words, self.display)
        self.hanja = HanjaPage(self.words, self.display)
        self.sentence = SentencePage(self.db, self.words, self.display)
        self.library = Library(self.db, self.words, self)
        self.speaker = Speaker(self.db, self.words, self)
        self.documents = DocumentsPage(self.db, self.library, self.speaker, self.display)
        self.listening = ListeningPage(self.db, self.words, self.speaker, self.display)
        self.speaking = SpeakingPage(self.db, self.words, self.speaker, self.display)
        self.finder = Finder(self.db, self)
        self.wiki = WikiPage(self.db, self.words, self.finder, self.display)
        self.graph = GraphPage(self.db, self.display)
        self.ai = AiRunner(self.db, self.finder, self)
        self.grammar = GrammarPage(self.db, self.display)
        self.reading = ReadingPage(self.db, self.words, self.ai, self.display)
        self.teacher = TeacherPage(self.db, self.words, self.finder, self.ai, self.display)
        self.writing = WritingPage(self.db, self.ai, self.display)
        self.vocabulary = VocabularyPage(self.db, self.display)
        self.review = ReviewPage(self.db, self.words, self.display)
        self.stats = StatsPage(self.db, self.ai, self.display)
        self.settings = SettingsPage(self.db, self.words, self.display)
        ready = {"홈": self.home, "통합사전": self.dictionary, "한자사전": self.hanja, "문장 분석": self.sentence,
                 "자료 등록": self.documents, "나의 지식 Wiki": self.wiki, "지식 그래프": self.graph,
                 "문법 백과사전": self.grammar, "독해 학습": self.reading, "듣기 학습": self.listening, "말하기 학습": self.speaking,
                 "AI 개인 선생님": self.teacher, "작문 첨삭": self.writing,
                 "개인 단어장": self.vocabulary, "복습 및 시험": self.review, "학습 통계": self.stats, "환경설정": self.settings}
        self.stack = QStackedWidget()
        for name, stage, plan in MENU:
            self.stack.addWidget(PlannedPage(name, stage, plan) if stage else ready[name])

        self.side = QTextBrowser()
        self.side.setObjectName("side")
        self.side.setOpenLinks(False)
        self.side.anchorClicked.connect(self.dictionary.handle_link)
        self.side_wanted = self.db.settings().get("side_panel", "1") == "1"

        self.home.search_requested.connect(self.search_for)
        self.home.word_requested.connect(self.open_word)
        self.hanja.entry_requested.connect(self.open_entry)
        self.sentence.entry_requested.connect(self.open_entry)
        self.dictionary.entry_requested.connect(self.open_entry)
        self.dictionary.hanja_requested.connect(self.open_hanja)
        self.dictionary.search_requested.connect(self.search_for)
        self.dictionary.side_changed.connect(self.side.setHtml)
        self.vocabulary.word_requested.connect(self.open_word)
        self.documents.word_requested.connect(self.open_word)
        self.documents.analyze_requested.connect(self.analyze_text)
        self.library.changed.connect(self._library_changed)
        self.wiki.document_requested.connect(self.open_document)
        self.wiki.graph_requested.connect(self.open_graph)
        self.graph.page_requested.connect(self.open_wiki)
        self.grammar.wiki_requested.connect(self.open_wiki)
        self.reading.grammar_requested.connect(self.open_grammar)
        self.sentence.grammar_requested.connect(self.open_grammar)
        self.reading.entry_requested.connect(self.open_entry)
        self.writing.analyze_requested.connect(self.analyze_text)
        self.teacher.link_requested.connect(self.open_link)
        for page in (self.dictionary, self.hanja, self.sentence, self.reading, self.grammar, self.vocabulary, self.review):
            page.speak.connect(self.speaker.play)
        self.home.review_requested.connect(lambda: self.go("복습 및 시험"))
        for page in (self.review, self.stats):
            page.word_requested.connect(self.open_word)
            page.grammar_requested.connect(self.open_grammar)
        self.stats.menu_requested.connect(self.go)
        self.reading.listen_requested.connect(self.open_listening)
        self.speaker.message.connect(lambda text: self.statusBar().showMessage(text, 8000))
        self.settings.changed.connect(self.change_setting)
        self.settings.check_ai.connect(self.check_ai)
        for page in (self.dictionary, self.sentence, self.documents, self.wiki, self.grammar, self.reading, self.teacher,
                     self.writing, self.vocabulary, self.settings, self.listening, self.speaking, self.review, self.stats):
            page.message.connect(lambda text: self.statusBar().showMessage(text, 5000))

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        for w in (self.menu, self.stack, self.side):
            self.split.addWidget(w)
        self.split.setSizes([190, 860, 250])
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(self.split, 1)
        self.setCentralWidget(root)
        self.statusBar()

    def _shortcuts(self) -> None:
        for keys, action in (
            ("Ctrl+F", self.focus_search), ("Ctrl+D", self.toggle_theme), ("Ctrl+I", self.toggle_side),
            ("Ctrl+S", self._save), ("Ctrl+Return", self._analyze), ("Ctrl+Enter", self._analyze), ("Ctrl+1", lambda: self.go("홈")), ("Ctrl+2", lambda: self.go("통합사전")),
            ("Ctrl+3", lambda: self.go("문장 분석")), ("Ctrl+4", lambda: self.go("개인 단어장")), ("Ctrl+5", lambda: self.go("한자사전")),
            ("Ctrl+6", lambda: self.go("자료 등록")), ("Ctrl+7", lambda: self.go("나의 지식 Wiki")), ("Ctrl+8", lambda: self.go("지식 그래프")),
            ("Ctrl+,", lambda: self.go("환경설정")), ("F11", self._fullscreen),
            ("Ctrl+=", lambda: self._zoom(1)), ("Ctrl++", lambda: self._zoom(1)), ("Ctrl+-", lambda: self._zoom(-1)),
        ):
            QShortcut(QKeySequence(keys), self, action)

    # ---- 동작 ---------------------------------------------------------
    def go(self, name: str) -> None:
        self.menu.setCurrentRow(next(i for i, m in enumerate(MENU) if m[0] == name))

    def _page_changed(self, row: int) -> None:
        self.speaker.stop()
        if self.speaking.recording:
            self.speaking.finish()
        self.stack.setCurrentIndex(row)
        self.stack.currentWidget().refresh()
        self._update_side()

    def _update_side(self) -> None:
        on_dictionary = self.stack.currentWidget() is self.dictionary
        self.side.setVisible(self.side_wanted and on_dictionary)
        self.side_button.setEnabled(on_dictionary)

    def focus_search(self) -> None:
        self.search_box.setFocus()
        self.search_box.selectAll()

    def search_for(self, text: str) -> None:
        self.search_box.setText(text)
        self.run_search()

    def run_search(self) -> None:
        query = self.search_box.text().strip()
        if not query:
            return
        language = self.language.currentData()
        self.db.record_search(query, language)
        self.dictionary.run_search(query, language)
        self._count_lookup()
        self.go("통합사전")

    def open_word(self, word: dict) -> None:
        """단어장 항목을 사전에서 연다."""
        entry_id = self.words.find(word["entry_key"], word["language"], word["headword"], word["reading"])
        if entry_id is None:
            self.statusBar().showMessage("지금 쓰는 사전에는 없는 단어입니다. 단어장의 내용은 그대로 있습니다.", 8000)
        else:
            self.open_entry(entry_id)

    def open_hanja(self, char: str) -> None:
        self.hanja.box.setText(char)
        self.hanja.run_search()
        self.go("한자사전")

    def open_entry(self, entry_id: int) -> None:
        self.dictionary.results.clear()
        self.dictionary.status.setText("선택한 단어")
        self.dictionary.show_entry(entry_id)
        self._count_lookup()
        self.go("통합사전")

    def _count_lookup(self) -> None:
        if self.dictionary.current and (e := self.words.entry(self.dictionary.current)):
            self.db.count_lookup(e)

    def _save(self) -> None:
        if self.stack.currentWidget() is self.sentence:
            self.sentence.save()
        elif self.stack.currentWidget() is self.wiki:
            self.wiki.save()

    def open_document(self, document_id: int, position: int) -> None:
        self.go("자료 등록")
        self.documents.open(document_id, position)

    def open_grammar(self, key: str) -> None:
        self.go("문법 백과사전")
        self.grammar.open(key)

    def open_listening(self, key: str) -> None:
        self.go("듣기 학습")
        self.listening.sources.open(key)
        self.listening.sources.refresh()

    def open_link(self, kind: str, value: str) -> None:
        """AI 선생님이 보여 준 근거 자료를 연다."""
        if kind == "entry":
            self.open_entry(int(value))
        elif kind == "grammar":
            self.open_grammar(value)
        elif kind == "page":
            self.open_wiki(int(value))
        elif kind == "document":
            document, _, position = value.partition("/")
            self.open_document(int(document), int(position))

    def open_graph(self, page_id: int) -> None:
        self.go("지식 그래프")
        self.graph.focus_on(page_id)

    def open_wiki(self, page_id: int) -> None:
        self.go("나의 지식 Wiki")
        self.wiki.open(page_id)

    def _library_changed(self) -> None:
        """자료 처리가 모두 끝나면 Wiki 와 의미 검색을 갱신한다."""
        if self.library.current is None and not self.db.documents.remaining():
            self.wiki.collect()

    def analyze_text(self, text: str) -> None:
        self.go("문장 분석")
        self.sentence.open_text(text)

    def _analyze(self) -> None:
        if self.stack.currentWidget() is self.sentence:
            self.sentence.start()

    def _fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def toggle_side(self) -> None:
        self.side_wanted = not self.side_wanted
        self.db.set_setting("side_panel", "1" if self.side_wanted else "0")
        self._update_side()

    def toggle_theme(self) -> None:
        self.change_setting("theme", "light" if self.display.dark else "dark")

    def _zoom(self, step: int) -> None:
        self.change_setting("font_size", str(theme.clamp(str(self.display.font_size + step), 9, 20, 11)))

    def change_setting(self, key: str, value: str) -> None:
        self.db.set_setting(key, value)
        if key == "ollama_port":
            self.check_ai()
        if key in ("ollama_port", "ai_model"):
            return
        # 화면들이 같은 Display 객체를 공유하므로 내용만 바꾼다
        self.display.__dict__.update(theme.Display.from_settings(self.db.settings()).__dict__)
        theme.apply(QApplication.instance(), self.display)
        self._paint_menu()
        self.settings.sync()
        self.stack.currentWidget().refresh()

    def _paint_menu(self) -> None:
        muted = QColor(self.display.colors.muted)
        for i, (_, stage, _) in enumerate(MENU):
            if stage:
                self.menu.item(i).setForeground(muted)
        self.theme_button.setText("밝은 모드" if self.display.dark else "다크 모드")

    def _count_time(self) -> None:
        """공부한 시간을 센다. 자리를 비운 시간은 넣지 않는다."""
        name = MENU[self.stack.currentIndex()][0]
        listening = self.speaker.active or self.speaker.recorder.stream is not None
        if name not in NOT_STUDY and (listening or self.isActiveWindow() and hardware.idle_seconds() < AWAY):
            self.db.reviews.add_time(name, TICK)

    # ---- 로컬 AI 상태 (화면이 멈추지 않도록 별도 스레드에서 확인) ----
    def check_ai(self) -> None:
        if self.pool.activeThreadCount() == 0:
            port = theme.clamp(self.db.settings().get("ollama_port"), 1024, 65535, ollama.DEFAULT_PORT)
            self.pool.start(_StatusTask(port, self.ai_signals))

    def _ai_status(self, status: ollama.OllamaStatus) -> None:
        self.ai_button.setText(status.text)
        self.settings.set_ai_status(status)
        self.sentence.set_ai_status(status)
        self.ai.set_status(status)

    def closeEvent(self, event) -> None:
        if self.wiki.dirty() and not self.wiki.can_leave():
            event.ignore()
            return
        self.timer.stop()
        self.clock.stop()
        self.review.shutdown()
        self.pool.waitForDone(3000)
        self.documents.finish_recording()
        self.speaker.shutdown()
        self.library.shutdown()
        self.reading.shutdown()
        self.ai.shutdown()
        self.finder.shutdown()
        self.sentence.shutdown()
        super().closeEvent(event)

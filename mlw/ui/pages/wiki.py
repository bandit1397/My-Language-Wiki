from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from ...db.database import LANGUAGES
from ...db.wiki import STALE_DAYS, TitleTaken
from ...wiki import folder, generate
from ...wiki import text as t
from ..common import button, confirm, label
from ..theme import Display, span
from .documents import snippet

VIEW, EDIT, HISTORY, CHECK, PROPOSALS = range(5)
NEW = -1
_DIFF = (("#d8efdc", "#fbdcd8"), ("#264a31", "#5c302c"))  # (추가, 삭제) 밝은 모드, 다크 모드


class _Browser(QTextBrowser):
    """문서 안의 그림 주소 등 외부 자원을 읽지 않고, 링크를 스스로 열지 않는다."""

    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)

    def loadResource(self, kind, name):
        return None


class WikiPage(QWidget):
    message = Signal(str)
    document_requested = Signal(int, int)
    graph_requested = Signal(int)

    def __init__(self, db, words, finder, display: Display):
        super().__init__()
        self.db, self.wiki, self.words, self.finder, self.display = db, db.wiki, words, finder, display
        self.current: int | None = None
        self.loaded: tuple | None = None  # 편집 칸에 넣은 원래 값
        self.query_number = 0
        self.keyword_hits: list[tuple] = []
        finder.found.connect(self._found)
        finder.progress.connect(self._status)
        finder.compared.connect(self._compared)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Wiki와 등록한 자료에서 찾기")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(300)
        self.search.returnPressed.connect(self.run_search)
        self.search.textChanged.connect(lambda text: None if text else self.fill())
        self.category = QComboBox()
        self.category.setMinimumHeight(32)
        self.category.addItem("모든 분류", "")
        for key, name in t.CATEGORIES.items():
            self.category.addItem(name, key)
        self.category.currentIndexChanged.connect(lambda _: self.fill())
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._chosen)
        self.list.itemActivated.connect(self._chosen)
        self.status = label("", "muted")
        self.auto = QCheckBox("단어장·자료를 자동으로 문서로 정리")
        self.auto.setChecked(db.settings().get("wiki_auto", "1") == "1")
        self.auto.toggled.connect(self._auto_changed)

        self.view = _Browser()
        self.view.anchorClicked.connect(self._link)
        self.checked_button = button("공부함 · 확인함", self.mark_checked)
        self.graph_button = button("그래프에서 보기", lambda: self.current and self.graph_requested.emit(self.current))
        self.delete_button = button("문서 삭제", self.delete)

        self.title = QLineEdit()
        self.title.setPlaceholderText("제목")
        self.title.setMaxLength(120)
        self.kind = QComboBox()
        for key, name in t.CATEGORIES.items():
            self.kind.addItem(name, key)
        self.language = QComboBox()
        for key, name in {"": "언어 없음", **LANGUAGES, "ko": "한국어"}.items():
            self.language.addItem(name, key)
        for combo in (self.kind, self.language):
            combo.setMinimumHeight(32)
        self.level = QLineEdit()
        self.level.setPlaceholderText("난이도")
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("태그 (쉼표로 구분)")
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("Markdown으로 씁니다. [[문서 제목]]을 쓰면 다른 문서와 이어집니다.")
        self.save_button = button("저장", self.save, "primary")
        self.save_button.setToolTip("Ctrl+S")
        self.cancel_button = button("고치기 취소", self.cancel)

        self.history = QListWidget()
        self.history.currentRowChanged.connect(lambda _: self._show_version())
        self.version = _Browser()
        self.restore_button = button("이 버전으로 복구", self.restore)
        self.report = _Browser()
        self.report.anchorClicked.connect(self._link)
        self.proposal_list = QListWidget()
        self.proposal_list.currentRowChanged.connect(lambda _: self._show_proposal())
        self.proposal = _Browser()
        self.approve_button = button("승인하고 반영", lambda: self._decide(True), "primary")
        self.reject_button = button("거절", lambda: self._decide(False))

        def row(*widgets, stretch=True) -> QHBoxLayout:
            box = QHBoxLayout()
            for w in widgets:
                box.addWidget(w)
            if stretch:
                box.addStretch(1)
            return box

        def tab(*items) -> QWidget:
            w = QWidget()
            box = QVBoxLayout(w)
            box.setContentsMargins(0, 8, 0, 0)
            for item, stretch in items:
                box.addLayout(item, stretch) if isinstance(item, QHBoxLayout) else box.addWidget(item, stretch)
            return w

        self.tabs = QTabWidget()
        self.tabs.addTab(tab((self.view, 1), (row(self.checked_button, self.graph_button, self.delete_button), 0)), "보기")
        self.tabs.addTab(tab((self.title, 0), (row(self.kind, self.language, self.level, self.tags, stretch=False), 0),
                             (self.body, 1), (row(self.save_button, self.cancel_button), 0)), "편집")
        self.tabs.addTab(tab((self.history, 1), (self.version, 2), (row(self.restore_button), 0)), "이력")
        self.tabs.addTab(tab((self.report, 1), (row(button("다시 점검", self._fill_report),
                                                    button("부족한 문서 보완 제안 만들기", self.suggest)), 0)), "점검")
        self.tabs.addTab(tab((self.proposal_list, 1), (self.proposal, 2), (row(self.approve_button, self.reject_button), 0)), "제안")
        self.tabs.currentChanged.connect(self._tab_changed)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        for w in (self.search, self.category):
            ll.addWidget(w)
        ll.addWidget(self.list, 1)
        ll.addWidget(self.status)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setSizes([300, 640])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 20)
        box.addWidget(label("나의 지식 Wiki", "title"))
        box.addLayout(row(button("새 문서", self.new, "primary"), button("전체 목차", self.show_index),
                          button("Obsidian 폴더로 내보내기", self.export), button("폴더에서 가져오기", self.bring_back), self.auto))
        box.addWidget(split, 1)
        self.fill()
        self._show()

    # ---- 목록과 검색 ----------------------------------------------------
    def refresh(self) -> None:
        self.collect()
        self.fill()
        if not self.dirty():
            self._show()
        self._tab_changed()

    def collect(self) -> None:
        """새 단어와 자료를 문서로 만든다. 있는 문서는 고치지 않는다."""
        if self.auto.isChecked() and (made := generate.create_new(self.db, self.words)):
            self.message.emit(f"단어장과 자료에서 새 문서 {made}개를 만들었습니다.")
            self.fill()
            QTimer.singleShot(30, self, self.collect)  # 많으면 나누어 만들어 화면이 멈추지 않게 한다
        self.finder.update_later()

    def _auto_changed(self, on: bool) -> None:
        self.db.set_setting("wiki_auto", "1" if on else "0")
        if on:
            self.refresh()

    def _add(self, text: str, data) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, data)
        self.list.addItem(item)

    def fill(self) -> None:
        self._status()
        if self.search.text().strip():
            return
        self.list.clear()
        for p in self.wiki.listing(self.category.currentData()):
            self._add(f"{p['title']}\n{t.CATEGORIES.get(p['category'], '')} · {t.AUTHORS[p['author']]} · {p['updated_at'][:10]}",
                      ("page", p["id"], 0))
            if p["id"] == self.current:
                self.list.setCurrentRow(self.list.count() - 1)
        if not self.list.count():
            self._add("아직 문서가 없습니다.\n[새 문서]를 누르거나 단어장에 단어를 넣어 보세요.", None)

    def _status(self) -> None:
        text = f"문서 {self.wiki.count():,}개"
        if not self.finder.available:
            text += "\n의미 검색 모델이 없어 낱말로만 찾습니다."
        elif self.finder.note:
            text += f"\n{self.finder.note} 낱말로는 찾을 수 있습니다."
        elif self.finder.waiting:
            text += f"\n뜻으로 찾기 준비 중: 남은 항목 {self.db.vectors.remaining():,}개"
        self.status.setText(text)

    def run_search(self) -> None:
        """낱말 결과를 먼저 보여 주고, 뜻이 가까운 결과를 이어서 합친다."""
        query = self.search.text().strip()
        if not query:
            return
        self.keyword_hits = [("page", p["id"], 0, p["title"], "Wiki", snippet(t.plain(p["body"]), query))
                             for p in self.wiki.search(query, 20)]
        self.keyword_hits += [("part", d["document_id"], d["position"], d["name"], d["label"], snippet(d["body"], query))
                              for d in self.db.documents.search(query, 20)]
        self._fill_hits([], waiting=self.finder.available)
        self.query_number = self.finder.query(query)

    def _found(self, number: int, near) -> None:
        if number != self.query_number or not self.search.text().strip():
            return
        meaning = []
        for kind, ref, start, length, _ in near or []:
            if p := self.db.vectors.passage(kind, ref, start, length):
                meaning.append((kind, p["id"], p.get("position", 0), p["title"], p["label"],
                                " ".join(t.plain(p["text"]).split())[:70]))
        self._fill_hits(meaning, failed=near is None)

    def _fill_hits(self, meaning: list[tuple], waiting: bool = False, failed: bool = False) -> None:
        self.list.clear()
        exact = {h[:3] for h in self.keyword_hits}
        for kind, ref, position, title, where, text in self.keyword_hits:
            self._add(f"{title} · {where}\n{text}", (kind, ref, position))
        for kind, ref, position, title, where, text in meaning:
            if (kind, ref, position) not in exact:
                self._add(f"{title} · {where} · 뜻이 비슷함(자동 추정)\n{text}", (kind, ref, position))
        if waiting:
            self._add("뜻이 비슷한 글을 찾는 중…", None)
        elif failed:
            self._add("뜻으로는 찾지 못했습니다. 빈 메모리가 부족할 때 이렇게 됩니다.", None)
        elif not self.list.count():
            self._add("찾은 글이 없습니다.", None)

    def _chosen(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data is None:
            return
        if data[0] == "part":
            self.document_requested.emit(data[1], data[2])
        else:
            self.open(data[1])

    # ---- 보기 ---------------------------------------------------------
    def dirty(self) -> bool:
        return self.loaded is not None and self._fields() != self.loaded

    def can_leave(self) -> bool:
        """고치던 글을 버려도 되는지 확인한다."""
        return not self.dirty() or confirm(self, "저장하지 않은 글", "고치던 글이 저장되지 않았습니다.\n버리고 계속할까요?", "버리기")

    def open(self, page_id: int) -> None:
        if page_id != self.current and not self.can_leave():
            return
        if self.wiki.get(page_id):
            self.current = page_id
            self.loaded = None
            self._show()
            self.tabs.setCurrentIndex(VIEW)

    def _render(self, browser: QTextBrowser, header: str, body: str, footer: str = "") -> None:
        document = QTextDocument()
        document.setDefaultFont(self.font())
        document.setMarkdown(t.to_markdown_links(body), QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                             | QTextDocument.MarkdownFeature.MarkdownNoHTML)
        html = document.toHtml()
        start, end = html.find(">", html.find("<body")) + 1, html.rfind("</body>")
        browser.setHtml(header + html[start:end] + footer)

    def _page_link(self, title: str, exists: bool = True) -> str:
        from urllib.parse import quote
        color = self.display.colors.accent if exists else self.display.colors.muted
        return f'<a href="wiki:{quote(title, safe="")}" style="text-decoration:none;">{span(title, color=color)}</a>' + (
            "" if exists else span(" (없는 문서)", color=color))

    def _show(self) -> None:
        page = self.wiki.get(self.current) if self.current and self.current != NEW else None
        if page is None and self.current != NEW:
            self.current = None
        c = self.display.colors
        for b in (self.checked_button, self.graph_button, self.delete_button):
            b.setEnabled(page is not None)
        if page:
            facts = [t.CATEGORIES.get(page["category"], ""), LANGUAGES.get(page["language"], ""), page["level"],
                     t.AUTHORS[page["author"]], f"고친 날 {page['updated_at'][:10]}", f"공부 {page['study_count']}번",
                     "확인함" if page["checked"] else "아직 확인 안 함", f"출처: {page['source']}" if page["source"] else "",
                     " ".join("#" + x for x in page["tags"])]
            header = (f"<p>{span(page['title'], size=self.display.font_size + 7, bold=True)}</p>"
                      f"<p>{span(' · '.join(filter(None, facts)), color=c.accent if page['author'] == 'ai' else c.muted)}</p>")
            footer = ""
            if page["document_id"]:
                footer += f'<p><a href="document:{page["document_id"]}">{span("등록한 원본 자료 열기", color=c.accent)}</a></p>'
            groups = (("이 문서가 가리키는 문서", [(x["title"], x["id"] is not None) for x in self.wiki.outlinks(page["id"])]),
                      ("이 문서를 가리키는 문서", [(x["title"], True) for x in self.wiki.backlinks(page["id"])]),
                      ("뜻이 가까운 문서 (자동 추정)", [(x["title"], True) for x in self.finder.related(page["id"])]))
            for name, items in groups:
                if items:
                    footer += f"<h4>{span(name)}</h4><p>" + " &nbsp; ".join(self._page_link(*x) for x in items) + "</p>"
            self._render(self.view, header, page["body"], footer)
        elif self.current != NEW:
            self.view.setHtml(f"<p>{span('왼쪽에서 문서를 고르거나 [새 문서]를 누르세요.', color=c.muted)}</p>")
        if self.loaded is None:
            self._load_editor(page)

    def show_index(self) -> None:
        self.current = None if not self.dirty() else self.current
        self._show()
        self.tabs.setCurrentIndex(VIEW)
        self._render(self.view, "", folder.index_text(self.wiki))

    def _link(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        value = unquote(value)
        if kind == "wiki":
            if page := self.wiki.by_title(value):
                self.open(page["id"])
            elif confirm(self, "없는 문서", f"'{value}' 문서가 아직 없습니다.\n새로 만들까요?", "만들기"):
                self.new(value)
        elif kind == "document" and value.isdigit():
            self.document_requested.emit(int(value), 0)
        elif kind == "merge":
            a, _, b = value.partition(",")
            self.merge(int(a), int(b))

    def mark_checked(self) -> None:
        if self.current and self.current != NEW:
            self.wiki.mark_checked(self.current)
            self._show()
            self.message.emit("공부한 횟수를 기록했습니다.")

    def delete(self) -> None:
        if self.current and self.current != NEW and confirm(
                self, "문서 삭제", "이 문서와 변경 이력을 모두 삭제할까요?\n되돌릴 수 없습니다. 단어장과 등록한 자료는 그대로 남습니다.", "삭제"):
            self.wiki.delete(self.current)
            self.current = self.loaded = None
            self.fill()
            self._show()
            self.message.emit("문서를 삭제했습니다.")

    # ---- 편집 ---------------------------------------------------------
    def _fields(self) -> tuple:
        return (self.title.text(), self.body.toPlainText(), self.kind.currentData(), self.language.currentData(),
                self.level.text(), self.tags.text())

    def _load_editor(self, page: dict | None, title: str = "") -> None:
        page = page or {"title": title, "body": "", "category": "knowledge", "language": "", "level": "", "tags": []}
        self.title.setText(page["title"])
        self.body.setPlainText(page["body"])
        self.kind.setCurrentIndex(max(0, self.kind.findData(page["category"])))
        self.language.setCurrentIndex(max(0, self.language.findData(page["language"])))
        self.level.setText(page["level"])
        self.tags.setText(", ".join(page["tags"]))
        self.loaded = self._fields()
        on = self.current is not None
        for w in (self.title, self.body, self.kind, self.language, self.level, self.tags, self.save_button, self.cancel_button):
            w.setEnabled(on)

    def new(self, title: str = "") -> None:
        if self.can_leave():
            self.current = NEW
            self._load_editor(None, title)
            self.loaded = ("", "", "knowledge", "", "", "")
            self.view.setHtml("")
            self.tabs.setCurrentIndex(EDIT)
            (self.body if title else self.title).setFocus()

    def save(self) -> None:
        if self.current is None:
            return
        title, body, category, language, level, tags = self._fields()
        fields = {"body": body, "category": category, "language": language, "level": level.strip(), "tags": tags.split(",")}
        try:
            if self.current == NEW:
                self.current = self.wiki.create(title, **fields)
            else:
                self.wiki.save(self.current, title=title, **fields)
        except TitleTaken:
            self.message.emit("같은 제목의 문서가 이미 있습니다. 다른 제목을 써 주세요.")
            return
        except ValueError:
            self.message.emit("제목을 입력해 주세요.")
            return
        self.loaded = None
        self.fill()
        self._show()
        self.tabs.setCurrentIndex(VIEW)
        self.finder.update_later()
        self.message.emit("문서를 저장했습니다.")

    def cancel(self) -> None:
        if self.can_leave():
            self.loaded = None
            if self.current == NEW:
                self.current = None
            self._show()
            self.tabs.setCurrentIndex(VIEW)

    # ---- 이력 ---------------------------------------------------------
    def _tab_changed(self) -> None:
        index = self.tabs.currentIndex()
        if index == HISTORY:
            self._fill_history()
        elif index == CHECK:
            self._fill_report()
        waiting = self.wiki.proposals()
        self.tabs.setTabText(PROPOSALS, f"제안 ({len(waiting)})" if waiting else "제안")
        if index == PROPOSALS:
            self._fill_proposals(waiting)

    def _fill_history(self) -> None:
        self.versions = self.wiki.versions(self.current) if self.current and self.current != NEW else []
        self.history.clear()
        for i, v in enumerate(self.versions):
            self.history.addItem(f"{v['created_at'][:16].replace('T', ' ')} · {t.AUTHORS[v['author']]}"
                                 f"{' · ' + v['note'] if v['note'] else ''}{' · 지금 내용' if i == 0 else ''}")
        self.history.setCurrentRow(0 if self.versions else -1)
        self._show_version()

    def _diff(self, browser: QTextBrowser, old: str, new: str, intro: str) -> None:
        added, removed = _DIFF[int(self.display.dark)]
        browser.setHtml(f"<p>{span(intro, color=self.display.colors.muted)}</p>" + t.diff_html(old, new, added, removed))

    def _show_version(self) -> None:
        i = self.history.currentRow()
        self.restore_button.setEnabled(i > 0)
        if i < 0:
            self.version.setHtml("")
        elif i + 1 < len(self.versions):
            self._diff(self.version, self.versions[i + 1]["body"], self.versions[i]["body"], "바로 앞 버전에서 바뀐 내용 (+ 추가, - 삭제)")
        else:
            self._render(self.version, "", self.versions[i]["body"])

    def restore(self) -> None:
        i = self.history.currentRow()
        if i > 0 and self.can_leave() and confirm(self, "버전 복구", "고른 버전의 내용으로 되돌릴까요?\n지금 내용도 이력에 남아 다시 돌아올 수 있습니다.", "복구"):
            self.wiki.restore(self.current, self.versions[i]["id"])
            self.loaded = None
            self.fill()
            self._show()
            self._fill_history()
            self.finder.update_later()

    # ---- 점검 ---------------------------------------------------------
    def _fill_report(self) -> None:
        self._show_report(None)
        self.finder.compare()

    def _compared(self, result) -> None:
        self._show_report(result or ([], []))

    def _show_report(self, result) -> None:
        def section(title: str, note: str, items: list[str]) -> str:
            more = f"<br>{span(f'그 밖에 {len(items) - 40}개', color=self.display.colors.muted)}" if len(items) > 40 else ""
            shown = "<br>".join(items[:40]) + more if items else span("없음", color=self.display.colors.muted)
            return f"<h4>{span(f'{title} ({len(items)})')}</h4><p>{span(note, color=self.display.colors.muted)}</p><p>{shown}</p>"

        link = self._page_link
        muted = self.display.colors.muted
        if result is None:
            compared = f"<p>{span('문서를 서로 비교하는 중…', color=muted)}</p>"
        else:
            compared = section("비슷한 문서", "내용이 많이 겹칩니다. [합치기 제안]은 바로 고치지 않고 제안을 만듭니다.", [
                f"{link(a['title'])} {span('↔')} {link(b['title'])} {span(f'{score:.0%} 겹침', color=muted)} "
                f'<a href="merge:{a["id"]},{b["id"]}">{span("합치기 제안", color=self.display.colors.accent)}</a>'
                for a, b, score in result[0]])
            compared += section("어긋나 보이는 설명", "거의 같은 문장인데 숫자나 '않다/없다' 같은 표현이 다릅니다. "
                                "자동 추정이므로 실제로 틀렸는지는 직접 확인하세요.", [
                f"{link(p['title'])}: {span(s)}<br>{link(q['title'])}: {span(other)}<br>" for p, s, q, other in result[1]])
        self.report.setHtml(
            compared
            + section("아직 없는 문서", "다른 문서가 가리키지만 아직 쓰지 않은 제목입니다.",
                      [link(x["title"], False) for x in self.wiki.missing()])
            + section("연결되지 않은 문서", "다른 문서와 [[ ]]로 이어지지 않았습니다.", [link(x["title"]) for x in self.wiki.orphans()])
            + section("내용이 부족한 문서", "설명이 거의 없습니다.", [link(x["title"]) for x in self.wiki.thin()])
            + section("오래된 문서", f"{STALE_DAYS}일 넘게 고치거나 확인하지 않았습니다.",
                      [link(x["title"]) + span(f"  {x['last'][:10]}", color=self.display.colors.muted) for x in self.wiki.stale()]))

    def merge(self, a: int, b: int) -> None:
        first, second = self.wiki.get(a), self.wiki.get(b)
        if first and second:
            author = "ai" if "ai" in (first["author"], second["author"]) else "user"
            self.wiki.propose(a, generate.merged(first, second), f"'{second['title']}'와 합치기", author)
            self.tabs.setCurrentIndex(PROPOSALS)
            self.message.emit("합치기 제안을 만들었습니다. 승인해도 다른 문서는 지우지 않습니다.")

    def suggest(self) -> None:
        made = generate.suggest_missing(self.db, self.words)
        self._tab_changed()
        self.message.emit(f"사전 설명을 붙이는 제안 {made}개를 만들었습니다." if made else "사전에서 보완할 문서를 찾지 못했습니다.")

    # ---- 제안 ---------------------------------------------------------
    def _fill_proposals(self, items: list[dict]) -> None:
        self.waiting = items
        self.proposal_list.clear()
        for x in items:
            self.proposal_list.addItem(f"{x['title']} · {x['reason']} · {t.AUTHORS[x['author']]}")
        self.proposal_list.setCurrentRow(0 if items else -1)
        self._show_proposal()

    def _show_proposal(self) -> None:
        i = self.proposal_list.currentRow()
        for b in (self.approve_button, self.reject_button):
            b.setEnabled(i >= 0)
        if i >= 0:
            self._diff(self.proposal, self.waiting[i]["current"], self.waiting[i]["body"], "승인하면 이렇게 바뀝니다 (+ 추가, - 삭제)")
        else:
            self.proposal.setHtml(f"<p>{span('기다리는 제안이 없습니다.', color=self.display.colors.muted)}</p>")

    def _decide(self, approve: bool) -> None:
        i = self.proposal_list.currentRow()
        if i < 0 or (approve and self.waiting[i]["page_id"] == self.current and not self.can_leave()):
            return
        self.wiki.decide(self.waiting[i]["id"], approve)
        if approve:
            if self.waiting[i]["page_id"] == self.current:
                self.loaded = None
            self.finder.update_later()
        self.fill()
        if not self.dirty():
            self._show()
        self._tab_changed()

    # ---- 폴더 ---------------------------------------------------------
    def export(self) -> None:
        if not confirm(self, "Obsidian 폴더로 내보내기",
                       "모든 Wiki 문서를 Markdown 파일로 저장합니다.\n이 파일은 암호화되지 않아 폴더를 볼 수 있는 사람은 누구나 읽을 수 있습니다.\n"
                       "OneDrive 같은 동기화 폴더는 피하세요.", "폴더 고르기"):
            return
        if name := QFileDialog.getExistingDirectory(self, "내보낼 폴더", self.db.settings().get("wiki_folder", "")):
            self.export_to(Path(name))

    def export_to(self, target: Path) -> None:
        try:
            r = folder.export(self.db, target)
        except OSError:
            self.message.emit("폴더에 쓸 수 없습니다. 다른 폴더를 골라 주세요.")
            return
        self.db.set_setting("wiki_folder", str(target))
        self.db.log("export", f"Wiki 문서 {r.written}개")
        text = f"{r.written}개를 저장했습니다."
        if r.skipped:
            text += f" 밖에서 고친 파일 {len(r.skipped)}개는 덮어쓰지 않았습니다. [폴더에서 가져오기]로 확인하세요."
        self.message.emit(text)

    def bring_back(self) -> None:
        if name := QFileDialog.getExistingDirectory(self, "가져올 폴더", self.db.settings().get("wiki_folder", "")):
            self.bring_from(Path(name))

    def bring_from(self, source: Path) -> None:
        r = folder.bring_back(self.db, source)
        self.fill()
        self.finder.update_later()
        self._tab_changed()
        text = f"새 문서 {r.created}개, 고친 내용 제안 {r.proposed}개를 가져왔습니다."
        if r.skipped:
            text += f" 읽지 못했거나 제목이 겹치는 파일 {len(r.skipped)}개는 건너뛰었습니다."
        self.message.emit(text)

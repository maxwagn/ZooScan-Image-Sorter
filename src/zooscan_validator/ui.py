from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QSize, QThreadPool, Signal, QEvent, QPointF, QPoint, QRect, QSettings, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QMouseEvent, QPalette, QPixmap, QWheelEvent, QImage
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QSlider, QSplitter, QStackedWidget,
    QToolBar, QVBoxLayout, QWidget, QSizePolicy, QComboBox, QStyle, QGroupBox,
    QRubberBand,
)

from .database import ValidationDatabase
from .exporter import export_validated_dataset
from .models import ImageItem
from .scanner import discover_images
from .cache import cached_thumbnail_path
from .thumbnail import ThumbnailJob

from PIL import Image, ImageEnhance

DEFAULT_PAGE_SIZE = 120
DEFAULT_THUMBNAIL_SIZE = 170

GROUP_COLORS = [
    "#2E86AB", "#E07A5F", "#3D9970", "#9B59B6", "#D4A017",
    "#C0392B", "#008B8B", "#6C5CE7", "#A0522D", "#607D8B",
]

def group_color(name: str) -> str:
    value = 0
    for char in (name or "Unassigned"):
        value = (value * 33 + ord(char)) & 0xFFFFFFFF
    return GROUP_COLORS[value % len(GROUP_COLORS)]

def display_group(item: ImageItem) -> str:
    return item.validated_class or item.suggested_class or "Unassigned"

def status_badge(item: ImageItem) -> tuple[str, str]:
    if item.status in {"accepted", "reclassified"}:
        return "✓", "Validated"
    if item.status == "rejected":
        return "!", "Rejected"
    if item.status == "skipped":
        return "?", "Skipped / unassigned"
    if item.validated_class or item.suggested_class:
        return "•", "Assigned/predicted, not validated"
    return "?", "Unassigned / pending"

# Deliberate defaults. A is reserved for Amphipoda as requested.
PREFERRED_CLASS_SHORTCUTS = {
    "A": "Amphipoda",
    "B": "Decapoda_Brachyura",
    "C": "Copepoda",
    "F": "Foraminifera",
    "M": "Mysidacea",
    "O": "Ostracoda",
    "P": "Polychaeta",
    "T": "Artefacts",
    "H": "Copepoda_Harpacticoida",
    "I": "Isopoda_juvenil",
    "G": "Gastropoda_diversa",
    "U": "Echinodermata_urchins",
}

# Modified shortcuts allow important classes to coexist with one-letter mappings.
PREFERRED_MODIFIED_SHORTCUTS = {
    "Shift+P": "Decapoda_Porcellanidae_Pisidia",
    "Shift+D": "Decapoda_diversa",
    "Shift+I": "Ispoda_diversa",
    "Shift+G": "Gastropoda_Trochidae",
    "Shift+E": "Echinodermata_bristleStars",
    "Shift+F": "Poychaeta_fury",
    "Shift+W": "Worms_diversa_Nemertea_Nematoda",
    "Shift+H": "Hair",
    "Shift+A": "Acari",
}


class ZoomableImageArea(QScrollArea):
    """Image canvas with native trackpad panning and pinch-to-zoom."""

    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(120, 100)
        self.image_label = QLabel("No image")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setStyleSheet("background:#222; color:white;")
        self.image_label.setMinimumSize(1, 1)
        self.setWidget(self.image_label)
        self._pixmap: QPixmap | None = None
        self.zoom_factor = 1.0
        self.viewport().installEventFilter(self)
        self.image_label.installEventFilter(self)

    def set_image(self, pixmap: QPixmap, preserve_zoom: bool = False) -> None:
        previous_zoom = self.zoom_factor
        self._pixmap = pixmap if not pixmap.isNull() else None
        self.zoom_factor = previous_zoom if preserve_zoom else 1.0
        self.image_label.setText("" if self._pixmap else "Could not load image")
        self._render()

    def clear_image(self, text: str = "No image") -> None:
        self._pixmap = None
        self.image_label.setPixmap(QPixmap())
        self.image_label.setText(text)
        self.image_label.resize(self.viewport().size())

    def fit_image(self) -> None:
        self.zoom_factor = 1.0
        self._render()

    def zoom_by(self, multiplier: float, anchor: QPointF | None = None) -> None:
        if not self._pixmap:
            return
        old = self.zoom_factor
        new = max(0.25, min(8.0, old * multiplier))
        if abs(new - old) < 0.0001:
            return
        if anchor is None:
            anchor = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        hbar, vbar = self.horizontalScrollBar(), self.verticalScrollBar()
        before_x = hbar.value() + anchor.x()
        before_y = vbar.value() + anchor.y()
        ratio = new / old
        self.zoom_factor = new
        self._render()
        hbar.setValue(round(before_x * ratio - anchor.x()))
        vbar.setValue(round(before_y * ratio - anchor.y()))

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.NativeGesture:
            gesture_type = event.gestureType()
            if gesture_type == Qt.NativeGestureType.ZoomNativeGesture:
                value = float(event.value())
                multiplier = max(0.5, min(1.5, 1.0 + value))
                position = event.position() if hasattr(event, "position") else QPointF(
                    self.viewport().width() / 2, self.viewport().height() / 2
                )
                self.zoom_by(multiplier, position)
                event.accept()
                return True
        if event.type() == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
            # Normal two-finger scrolling remains native panning. Ctrl+wheel is
            # an additional zoom option for conventional mouse users.
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = event.angleDelta().y()
                self.zoom_by(1.15 if delta > 0 else 1 / 1.15, event.position())
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.zoom_factor <= 1.0:
            self._render()

    def _render(self) -> None:
        if not self._pixmap:
            return
        fit = self._pixmap.scaled(
            self.viewport().size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        size = QSize(
            max(1, round(fit.width() * self.zoom_factor)),
            max(1, round(fit.height() * self.zoom_factor)),
        )
        scaled = self._pixmap.scaled(
            size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self.image_label.setPixmap(scaled)
        self.image_label.resize(scaled.size())
        self.zoom_changed.emit(self.zoom_factor)


class ImagePreviewDialog(QDialog):
    PREVIEW_SIZE = 1400

    def __init__(self, item: ImageItem, cache_root: Path, parent=None):
        super().__init__(parent)
        self.item = item
        self.cache_root = cache_root
        self.setWindowTitle(item.filename)
        self.resize(900, 720)
        self.setMinimumSize(520, 400)
        self.thread_pool = QThreadPool(self)
        self.thread_pool.setMaxThreadCount(1)
        self.active_jobs: set[ThumbnailJob] = set()

        layout = QVBoxLayout(self)
        title = QLabel(f"{item.filename} — predicted: {item.suggested_class}")
        title.setWordWrap(True)
        layout.addWidget(title)
        controls = QHBoxLayout()
        zoom_out = QPushButton("−")
        fit = QPushButton("Fit")
        zoom_in = QPushButton("+")
        self.zoom_label = QLabel("100%")
        controls.addStretch(1)
        controls.addWidget(zoom_out)
        controls.addWidget(fit)
        controls.addWidget(zoom_in)
        controls.addWidget(self.zoom_label)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.viewer = ZoomableImageArea()
        layout.addWidget(self.viewer, 1)
        close_button = QPushButton("Close [Esc]")
        close_button.clicked.connect(self.accept)
        layout.addWidget(close_button)

        zoom_out.clicked.connect(lambda: self.viewer.zoom_by(0.8))
        zoom_in.clicked.connect(lambda: self.viewer.zoom_by(1.25))
        fit.clicked.connect(self.viewer.fit_image)
        self.viewer.zoom_changed.connect(
            lambda value: self.zoom_label.setText(f"{round(value * 100)}%")
        )
        self._load_image()

    def _load_image(self) -> None:
        quick = cached_thumbnail_path(self.cache_root, self.item.source_path, DEFAULT_THUMBNAIL_SIZE)
        if quick.exists() and quick.stat().st_size > 0:
            self.viewer.set_image(QPixmap(str(quick)))
        else:
            self.viewer.clear_image("Loading image…")
        target = cached_thumbnail_path(self.cache_root, self.item.source_path, self.PREVIEW_SIZE)
        if target.exists() and target.stat().st_size > 0:
            self.viewer.set_image(QPixmap(str(target)))
            return
        job = ThumbnailJob(self.item.id, self.item.source_path, self.cache_root, self.PREVIEW_SIZE)
        self.active_jobs.add(job)
        job.signals.ready.connect(
            lambda image_id, path, current_job=job: self._job_ready(current_job, image_id, path)
        )
        job.signals.failed.connect(
            lambda image_id, error, current_job=job: self._job_failed(current_job, image_id, error)
        )
        self.thread_pool.start(job)

    def _job_ready(self, job: ThumbnailJob, image_id: int, path: str) -> None:
        try:
            if image_id == self.item.id:
                self.viewer.set_image(QPixmap(path))
        finally:
            self.active_jobs.discard(job)

    def _job_failed(self, job: ThumbnailJob, image_id: int, error: str) -> None:
        try:
            self.viewer.setToolTip(error)
        finally:
            self.active_jobs.discard(job)



class ThumbnailTile(QFrame):
    activated = Signal(int, object)
    preview_requested = Signal(int)

    def __init__(self, item: ImageItem, image_size: int):
        super().__init__()
        self.item = item
        self.image_size = image_size
        self.selected = False
        self.actionable = item.status in {"pending", "skipped"}
        self.setObjectName("thumbnailTile")
        # Validation is a status, not a lock: completed images remain selectable.
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(image_size + 12, image_size + 66)
        self.setToolTip(str(item.source_path))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(3)

        header = QHBoxLayout()
        badge, meaning = status_badge(item)
        self.badge_label = QLabel(badge)
        self.badge_label.setFixedSize(22, 22)
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_label.setToolTip(meaning)
        self.badge_label.setStyleSheet("font-weight:bold; background:rgba(30,30,30,190); color:white; border-radius:11px;")
        self.group_label = QLabel(display_group(item))
        self.group_label.setToolTip(display_group(item))
        self.group_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.group_label.setText(self.group_label.fontMetrics().elidedText(display_group(item), Qt.TextElideMode.ElideRight, image_size - 30))
        header.addWidget(self.badge_label)
        header.addWidget(self.group_label, 1)
        layout.addLayout(header)

        self.image_label = QLabel("Loading…")
        self.image_label.setFixedSize(image_size, image_size)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setStyleSheet(
            "background:#292929; color:#ddd; border:1px solid #555;"
        )
        self.image_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.name_label = QLabel()
        self.name_label.setFixedHeight(24)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.name_label.setToolTip(item.filename)
        self.name_label.setText(
            self.name_label.fontMetrics().elidedText(
                item.filename, Qt.TextElideMode.ElideMiddle, image_size - 6
            )
        )

        layout.addWidget(self.image_label)
        layout.addWidget(self.name_label)
        if not self.actionable:
            self.name_label.setText(f"✓ {item.status}: " + self.name_label.text())
            self.setToolTip(f"{item.source_path}\nStatus: {item.status}\nValidated class: {item.validated_class or '—'}")
        self._update_style()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.item.id, event.modifiers())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.preview_requested.emit(self.item.id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._update_style()

    def _update_style(self) -> None:
        border = group_color(display_group(self.item))
        if self.selected:
            self.setStyleSheet(
                f"QFrame#thumbnailTile {{ border:4px solid #1976d2; background:#dcecff; border-radius:5px; }}"
                f"QLabel {{ color:#111; }}"
            )
        elif not self.actionable:
            self.setStyleSheet(
                f"QFrame#thumbnailTile {{ border:3px solid {border}; background:#f1f1f1; border-radius:5px; }}"
                "QLabel { color:#666; }"
            )
        else:
            self.setStyleSheet(
                f"QFrame#thumbnailTile {{ border:3px solid {border}; background:transparent; border-radius:5px; }}"
            )

    def set_thumbnail(self, path: Path) -> None:
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.set_error("Could not load")
            return
        self.image_label.setText("")
        self.image_label.setPixmap(
            pixmap.scaled(
                self.image_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        )
        # Keep the familiar processed/dimmed appearance for completed items,
        # while the surrounding tile itself remains fully selectable and editable.
        self.image_label.setEnabled(self.actionable)

    def set_error(self, message: str) -> None:
        self.image_label.setPixmap(QPixmap())
        self.image_label.setText("Could not load")
        self.image_label.setToolTip(message)


class ClassChooser(QDialog):
    def __init__(self, classes: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose class")
        self.resize(520, 600)
        self.selected_class: str | None = None
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Type to filter classes…")
        self.list = QListWidget()
        self.list.addItems(classes)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        self.search.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(self._choose)
        self.search.returnPressed.connect(self._choose_current)

    def _filter(self, text: str) -> None:
        text = text.lower().strip()
        first_visible: QListWidgetItem | None = None
        for i in range(self.list.count()):
            item = self.list.item(i)
            hidden = text not in item.text().lower()
            item.setHidden(hidden)
            if not hidden and first_visible is None:
                first_visible = item
        if first_visible:
            self.list.setCurrentItem(first_visible)

    def _choose(self, item: QListWidgetItem) -> None:
        self.selected_class = item.text()
        self.accept()

    def _choose_current(self) -> None:
        item = self.list.currentItem()
        if item and not item.isHidden():
            self._choose(item)


class BatchView(QWidget):
    page_requested = Signal(int)
    page_size_changed = Signal(int)
    undo_requested = Signal()

    def __init__(self, decision_callback: Callable, preview_callback: Callable):
        super().__init__()
        self.decision_callback = decision_callback
        self.preview_callback = preview_callback
        self.items: list[ImageItem] = []
        self.tiles: dict[int, ThumbnailTile] = {}
        self.thread_pool = QThreadPool(self)
        self.thread_pool.setMaxThreadCount(8)
        self.active_jobs: set[ThumbnailJob] = set()
        # Incremented whenever the grid is rebuilt. Results from an older
        # folder/page are ignored, and queued jobs are cleared immediately.
        self.thumbnail_generation = 0
        self.thumb_size = DEFAULT_THUMBNAIL_SIZE
        self.cache_root = Path()
        self.page = 0
        self.page_size = DEFAULT_PAGE_SIZE
        self.total = 0
        self.label = ""
        self.last_active_image_id: int | None = None
        self.selection_anchor_id: int | None = None
        self._rubber_origin = QPoint()

        root = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        controls = QHBoxLayout()
        self.select_all = QPushButton("Select all")
        self.clear = QPushButton("Clear")
        self.invert = QPushButton("Invert")
        self.preview = QPushButton("Open selected")
        self.accept_selected = QPushButton("✓ Validate selected [Space]")
        self.reclassify = QPushButton("Move selected to class…")
        self.skip_selected = QPushButton("Skip selected [S]")
        self.reject = QPushButton("Reject selected [R]")
        self.remove_validation = QPushButton("Remove validation")
        self.approve_remaining = QPushButton("✓ Validate all remaining")
        self.undo_button = QPushButton("Undo [⌘/Ctrl+Z]")
        for widget in [self.select_all, self.clear, self.invert, self.preview]:
            controls.addWidget(widget)
        controls.addStretch(1)
        root.addLayout(controls)

        decision_controls = QGridLayout()
        decision_buttons = [self.accept_selected, self.reclassify, self.skip_selected,
                            self.reject, self.remove_validation, self.approve_remaining, self.undo_button]
        for index, widget in enumerate(decision_buttons):
            widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            decision_controls.addWidget(widget, index // 3, index % 3)
        root.addLayout(decision_controls)

        navigation = QHBoxLayout()
        navigation.addWidget(QLabel("Images per page"))
        self.page_size_combo = QComboBox()
        self.page_size_combo.addItem("120", 120)
        self.page_size_combo.addItem("500", 500)
        self.page_size_combo.addItem("1000", 1000)
        self.page_size_combo.addItem("All", 0)
        navigation.addWidget(self.page_size_combo)
        self.previous_page = QPushButton("← Previous page")
        self.page_label = QLabel()
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.next_page = QPushButton("Next page →")
        navigation.addWidget(self.previous_page)
        navigation.addWidget(self.page_label, 1)
        navigation.addWidget(self.next_page)
        root.addLayout(navigation)

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Thumbnail size"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(110, 250)
        self.slider.setValue(self.thumb_size)
        size_row.addWidget(self.slider)
        root.addLayout(size_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.grid = QGridLayout(self.container)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setSpacing(8)
        self.scroll.setWidget(self.container)
        self.scroll.viewport().installEventFilter(self)
        self._rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self.scroll.viewport())
        self._rubber_modifiers = Qt.KeyboardModifier.NoModifier
        root.addWidget(self.scroll, 1)

        self.select_all.clicked.connect(self.select_all_visible)
        self.clear.clicked.connect(self.clear_selection)
        self.invert.clicked.connect(self._invert)
        self.preview.clicked.connect(self._preview_selected)
        self.accept_selected.clicked.connect(lambda: self.decision_callback(self.selected_ids(), "accept_suggested", None, "batch"))
        self.skip_selected.clicked.connect(lambda: self.decision_callback(self.selected_ids(), "skipped", None, "batch"))
        self.reject.clicked.connect(lambda: self.decision_callback(self.selected_ids(), "rejected", None, "batch"))
        self.remove_validation.clicked.connect(lambda: self.decision_callback(self.selected_ids(), "remove_validation", None, "batch"))
        self.reclassify.clicked.connect(lambda: self.decision_callback(self.selected_ids(), "choose", None, "batch"))
        self.approve_remaining.clicked.connect(self._approve_unselected)
        self.undo_button.clicked.connect(self.undo_requested.emit)
        self.previous_page.clicked.connect(lambda: self.page_requested.emit(max(0, self.page - 1)))
        self.next_page.clicked.connect(lambda: self.page_requested.emit(self.page + 1))
        self.page_size_combo.currentIndexChanged.connect(self._page_size_selected)
        self.slider.sliderReleased.connect(self._resize)

    def configure_cache(self, cache_root: Path) -> None:
        self.cache_root = cache_root

    def set_page_size(self, page_size: int) -> None:
        self.page_size = page_size
        target = self.page_size_combo.findData(page_size)
        if target >= 0 and target != self.page_size_combo.currentIndex():
            self.page_size_combo.blockSignals(True)
            self.page_size_combo.setCurrentIndex(target)
            self.page_size_combo.blockSignals(False)

    def _page_size_selected(self) -> None:
        value = int(self.page_size_combo.currentData())
        self.page_size = value
        self.page_size_changed.emit(value)

    def load_page(self, items: list[ImageItem], label: str, page: int, total: int) -> None:
        self.items = items
        self.label = label
        self.page = page
        self.total = total
        pages = 1 if self.page_size == 0 else max(1, math.ceil(total / self.page_size))
        actionable = sum(1 for item in items if item.status in {"pending", "skipped"})
        self.info.setText(
            f"{label} — {total} total; {actionable} awaiting review on this page. Completed images remain selectable for correction."
        )
        self.page_label.setText(f"Page {page + 1} of {pages} · showing {len(items)} images")
        self.previous_page.setEnabled(page > 0)
        self.next_page.setEnabled(page + 1 < pages)
        self._rebuild()

    def selected_ids(self) -> list[int]:
        return [image_id for image_id, tile in self.tiles.items() if tile.selected]

    def apply_class_shortcut(self, class_name: str) -> bool:
        ids = self.selected_ids()
        if not ids:
            return False
        self.decision_callback(ids, "class_shortcut", class_name, "batch")
        return True

    def _approve_unselected(self) -> None:
        ids = [image_id for image_id, tile in self.tiles.items() if tile.actionable and not tile.selected]
        self.decision_callback(ids, "accept_suggested", None, "batch")

    def _set_all(self, selected: bool) -> None:
        for tile in self.tiles.values():
            tile.set_selected(selected)

    def _invert(self) -> None:
        for tile in self.tiles.values():
            tile.set_selected(not tile.selected)

    def _preview_selected(self) -> None:
        ids = self.selected_ids()
        if ids:
            self._preview_image(ids[0])

    def _resize(self) -> None:
        self.thumb_size = self.slider.value()
        self._rebuild()

    def _clear_grid(self) -> None:
        while self.grid.count():
            child = self.grid.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self.tiles.clear()

    def _rebuild(self) -> None:
        # Ignore results from an older folder/page and discard work that has
        # not started yet. Cached thumbnails are still resolved immediately on
        # the GUI thread, matching the fast behaviour of the earlier build.
        self.thumbnail_generation += 1
        generation = self.thumbnail_generation
        self.thread_pool.clear()

        self._clear_grid()
        tile_width = self.thumb_size + 20
        columns = max(2, self.scroll.viewport().width() // tile_width)
        for index, image in enumerate(self.items):
            tile = ThumbnailTile(image, self.thumb_size)
            tile.activated.connect(self._tile_activated)
            tile.preview_requested.connect(self._preview_image)
            self.tiles[image.id] = tile
            self.grid.addWidget(tile, index // columns, index % columns)

            # Cache hits are the common case after the first visit. Resolve
            # them immediately instead of placing every image behind the
            # worker queue; only actual thumbnail generation runs in workers.
            target = cached_thumbnail_path(
                self.cache_root, image.source_path, self.thumb_size
            )
            if target.exists():
                try:
                    cached_ok = target.stat().st_size > 0
                except OSError:
                    cached_ok = False
                if cached_ok:
                    tile.set_thumbnail(target)
                    continue

            job = ThumbnailJob(
                image.id, image.source_path, self.cache_root, self.thumb_size
            )
            self.active_jobs.add(job)
            job.signals.ready.connect(
                lambda image_id, cache_path, current_job=job, current_generation=generation:
                self._thumbnail_job_ready(
                    current_job, current_generation, image_id, cache_path
                )
            )
            job.signals.failed.connect(
                lambda image_id, error, current_job=job, current_generation=generation:
                self._thumbnail_job_failed(
                    current_job, current_generation, image_id, error
                )
            )
            self.thread_pool.start(job)

    def _tile_activated(self, image_id: int, modifiers) -> None:
        self.last_active_image_id = image_id
        additive = bool(modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        ranged = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)

        if ranged and self.selection_anchor_id in self.tiles:
            ordered_ids = [item.id for item in self.items]
            start = ordered_ids.index(self.selection_anchor_id)
            end = ordered_ids.index(image_id)
            low, high = sorted((start, end))
            range_ids = set(ordered_ids[low:high + 1])
            if not additive:
                self._set_all(False)
            for selected_id in range_ids:
                tile = self.tiles.get(selected_id)
                if tile:
                    tile.set_selected(True)
            return

        tile = self.tiles.get(image_id)
        if tile is None:
            return
        if additive:
            tile.set_selected(not tile.selected)
        else:
            self._set_all(False)
            tile.set_selected(True)
        self.selection_anchor_id = image_id

    def clear_selection(self) -> None:
        self._set_all(False)
        self.selection_anchor_id = None

    def select_all_visible(self) -> None:
        self._set_all(True)
        if self.items and self.selection_anchor_id not in self.tiles:
            self.selection_anchor_id = self.items[0].id

    def eventFilter(self, watched, event) -> bool:
        if watched is self.scroll.viewport():
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._rubber_origin = event.position().toPoint()
                self._rubber_modifiers = event.modifiers()
                self._rubber_band.setGeometry(QRect(self._rubber_origin, QSize()))
                self._rubber_band.show()
                return True
            if event.type() == QEvent.Type.MouseMove and self._rubber_band.isVisible():
                rect = QRect(self._rubber_origin, event.position().toPoint()).normalized()
                self._rubber_band.setGeometry(rect)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and self._rubber_band.isVisible():
                selection_rect = self._rubber_band.geometry()
                self._rubber_band.hide()
                additive = bool(self._rubber_modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
                if not additive:
                    self._set_all(False)
                touched: list[int] = []
                viewport = self.scroll.viewport()
                for item in self.items:
                    tile = self.tiles.get(item.id)
                    if tile is None:
                        continue
                    top_left = tile.mapTo(viewport, QPoint(0, 0))
                    tile_rect = QRect(top_left, tile.size())
                    if selection_rect.intersects(tile_rect):
                        tile.set_selected(True)
                        touched.append(item.id)
                if touched:
                    self.selection_anchor_id = touched[-1]
                    self.last_active_image_id = touched[-1]
                return True
        return super().eventFilter(watched, event)

    def _preview_image(self, image_id: int) -> None:
        self.last_active_image_id = image_id
        self.preview_callback(image_id)

    def preferred_image_id(self) -> int | None:
        selected = self.selected_ids()
        if selected:
            return selected[0]
        if self.last_active_image_id in self.tiles:
            return self.last_active_image_id
        return self.items[0].id if self.items else None

    def _thumbnail_job_ready(
        self, job: ThumbnailJob, generation: int, image_id: int, cache_path: str
    ) -> None:
        try:
            if generation == self.thumbnail_generation:
                self._thumbnail_ready(image_id, cache_path)
        finally:
            self.active_jobs.discard(job)

    def _thumbnail_job_failed(
        self, job: ThumbnailJob, generation: int, image_id: int, error: str
    ) -> None:
        try:
            if generation == self.thumbnail_generation:
                self._thumbnail_failed(image_id, error)
        finally:
            self.active_jobs.discard(job)

    def _thumbnail_ready(self, image_id: int, cache_path: str) -> None:
        tile = self.tiles.get(image_id)
        if tile:
            tile.set_thumbnail(Path(cache_path))

    def _thumbnail_failed(self, image_id: int, error: str) -> None:
        tile = self.tiles.get(image_id)
        if tile:
            tile.set_error(error)


class SingleView(QWidget):
    undo_requested = Signal()
    navigation_requested = Signal(int)

    PREVIEW_SIZE = 1000

    def __init__(self, decision_callback: Callable):
        super().__init__()
        self.decision_callback = decision_callback
        self.items: list[ImageItem] = []
        self.index = 0
        self.current_pixmap: QPixmap | None = None
        self.original_pixmap: QPixmap | None = None
        self._showing_original = False
        self.adjustment_timer = QTimer(self)
        self.adjustment_timer.setSingleShot(True)
        self.adjustment_timer.setInterval(60)
        self.cache_root = Path()
        self.thread_pool = QThreadPool(self)
        self.thread_pool.setMaxThreadCount(1)
        self.active_jobs: set[ThumbnailJob] = set()
        self.current_image_id: int | None = None
        self.zoom_factor = 1.0

        root = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.info.setWordWrap(True)
        root.addWidget(self.info)

        zoom_row = QHBoxLayout()
        self.zoom_out = QPushButton("− Zoom out")
        self.zoom_reset = QPushButton("Fit")
        self.zoom_in = QPushButton("+ Zoom in")
        self.zoom_label = QLabel("100%")
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom_row.addStretch(1)
        zoom_row.addWidget(self.zoom_out)
        zoom_row.addWidget(self.zoom_reset)
        zoom_row.addWidget(self.zoom_in)
        zoom_row.addWidget(self.zoom_label)
        zoom_row.addStretch(1)
        root.addLayout(zoom_row)

        self.adjustments = QGroupBox("Image adjustments (temporary)")
        self.adjustments.setCheckable(True)
        self.adjustments.setChecked(False)
        adjustment_box_layout = QVBoxLayout(self.adjustments)
        self.adjustment_content = QWidget()
        adjustment_layout = QGridLayout(self.adjustment_content)
        adjustment_box_layout.addWidget(self.adjustment_content)
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setRange(50, 180)
        self.brightness.setValue(100)
        self.contrast = QSlider(Qt.Orientation.Horizontal)
        self.contrast.setRange(40, 180)
        self.contrast.setValue(100)
        self.gamma = QSlider(Qt.Orientation.Horizontal)
        self.gamma.setRange(40, 220)
        self.gamma.setValue(100)
        self.brightness_value = QLabel("100%")
        self.contrast_value = QLabel("100%")
        self.gamma_value = QLabel("1.00")
        adjustment_layout.addWidget(QLabel("Brightness"), 0, 0)
        adjustment_layout.addWidget(self.brightness, 0, 1)
        adjustment_layout.addWidget(self.brightness_value, 0, 2)
        adjustment_layout.addWidget(QLabel("Contrast"), 1, 0)
        adjustment_layout.addWidget(self.contrast, 1, 1)
        adjustment_layout.addWidget(self.contrast_value, 1, 2)
        adjustment_layout.addWidget(QLabel("Gamma"), 2, 0)
        adjustment_layout.addWidget(self.gamma, 2, 1)
        adjustment_layout.addWidget(self.gamma_value, 2, 2)
        self.reset_adjustments = QPushButton("Reset adjustments")
        self.show_original = QPushButton("Hold to show original")
        adjustment_layout.addWidget(self.reset_adjustments, 3, 1)
        adjustment_layout.addWidget(self.show_original, 3, 2)
        root.addWidget(self.adjustments)
        self.adjustment_content.setVisible(False)
        self.adjustments.toggled.connect(self.adjustment_content.setVisible)

        self.image_scroll = ZoomableImageArea()
        self.image = self.image_scroll.image_label
        self.image_scroll.zoom_changed.connect(self._zoom_changed)
        root.addWidget(self.image_scroll, 1)

        actions = QGridLayout()
        self.previous = QPushButton("Previous")
        self.accept = QPushButton("✓ Validate predicted [Space]")
        self.other = QPushButton("Choose another class…")
        self.skip = QPushButton("Skip [S]")
        self.reject = QPushButton("Reject [R]")
        self.remove_validation = QPushButton("Remove validation")
        self.next = QPushButton("Next")
        self.undo_button = QPushButton("Undo [⌘/Ctrl+Z]")
        action_buttons = [self.previous, self.accept, self.other, self.skip, self.reject, self.remove_validation, self.undo_button, self.next]
        for index, button in enumerate(action_buttons):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            actions.addWidget(button, index // 4, index % 4)
        root.addLayout(actions)

        self.accept.clicked.connect(lambda: self._decide("accept_suggested"))
        self.other.clicked.connect(lambda: self._decide("choose"))
        self.skip.clicked.connect(lambda: self._decide("skipped"))
        self.reject.clicked.connect(lambda: self._decide("rejected"))
        self.remove_validation.clicked.connect(lambda: self._decide("remove_validation"))
        self.previous.clicked.connect(lambda: self._move(-1))
        self.next.clicked.connect(lambda: self._move(1))
        self.undo_button.clicked.connect(self.undo_requested.emit)
        self.zoom_in.clicked.connect(lambda: self._change_zoom(1.25))
        self.zoom_out.clicked.connect(lambda: self._change_zoom(0.8))
        self.zoom_reset.clicked.connect(self._reset_zoom)
        self.brightness.valueChanged.connect(self._schedule_adjustment)
        self.contrast.valueChanged.connect(self._schedule_adjustment)
        self.gamma.valueChanged.connect(self._schedule_adjustment)
        self.adjustment_timer.timeout.connect(self._apply_adjustments)
        self.reset_adjustments.clicked.connect(self._reset_adjustments)
        self.show_original.pressed.connect(self._show_original_image)
        self.show_original.released.connect(self._show_adjusted_image)

    def configure_cache(self, cache_root: Path) -> None:
        self.cache_root = cache_root

    def load_items(self, items: list[ImageItem], start_id: int | None = None) -> None:
        self.items = items
        self.index = 0
        if start_id is not None:
            for i, item in enumerate(items):
                if item.id == start_id:
                    self.index = i
                    break
        self._show_current()

    def current_item(self) -> ImageItem | None:
        return self.items[self.index] if self.items else None

    def apply_class_shortcut(self, class_name: str) -> bool:
        item = self.current_item()
        if not item:
            return False
        self.decision_callback([item.id], "class_shortcut", class_name, "single")
        return True

    def _decide(self, action: str) -> None:
        item = self.current_item()
        if item:
            self.decision_callback([item.id], action, None, "single")

    def _move(self, amount: int) -> None:
        if not self.items:
            return
        target = self.index + amount
        if 0 <= target < len(self.items):
            self.index = target
            self._show_current()
        else:
            self.navigation_requested.emit(1 if amount > 0 else -1)

    def _drop_queued_preview_jobs(self) -> None:
        # Keep at most the currently running job. Jobs still waiting in the
        # pool are irrelevant once the reviewer has moved to another image.
        for job in list(self.active_jobs):
            if self.thread_pool.tryTake(job):
                self.active_jobs.discard(job)

    def _show_current(self) -> None:
        self._drop_queued_preview_jobs()
        item = self.current_item()
        if not item:
            self.info.setText("No pending images")
            self.current_pixmap = None
            self.original_pixmap = None
            self.image_scroll.clear_image("Finished")
            return
        actionable = item.status in {"pending", "skipped"}
        status_text = "Ready for review" if actionable else f"Reviewed — {item.status} → {item.validated_class or 'no class'}"
        position = f"{self.index + 1}/{len(self.items)} — " if len(self.items) > 1 else ""
        self.info.setText(
            f"{position}{status_text} — Predicted: {item.suggested_class} — "
            f"Source: {item.source_class} — {item.filename}"
        )
        # Reviewed images can be corrected or explicitly returned to pending.
        for button in [self.accept, self.other, self.skip, self.reject]:
            button.setEnabled(True)
        self.remove_validation.setEnabled(not actionable)
        self.current_image_id = item.id
        self.zoom_factor = 1.0
        self._reset_adjustments(render=False)
        self._update_zoom_label()

        # Show an already-generated batch thumbnail immediately. This makes
        # advancing through single mode feel instant while a sharper preview
        # is generated in the background only when needed.
        quick = cached_thumbnail_path(self.cache_root, item.source_path, DEFAULT_THUMBNAIL_SIZE)
        if quick.exists() and quick.stat().st_size > 0:
            self._set_preview(item.id, quick, temporary=True)
        else:
            self.current_pixmap = None
            self.image_scroll.clear_image("Loading image…")

        target = cached_thumbnail_path(self.cache_root, item.source_path, self.PREVIEW_SIZE)
        if target.exists() and target.stat().st_size > 0:
            self._set_preview(item.id, target)
            return

        job = ThumbnailJob(item.id, item.source_path, self.cache_root, self.PREVIEW_SIZE)
        self.active_jobs.add(job)
        job.signals.ready.connect(
            lambda image_id, path, current_job=job:
            self._preview_job_ready(current_job, image_id, Path(path))
        )
        job.signals.failed.connect(
            lambda image_id, error, current_job=job:
            self._preview_job_failed(current_job, image_id, error)
        )
        self.thread_pool.start(job)

    def _preview_job_ready(self, job: ThumbnailJob, image_id: int, path: Path) -> None:
        try:
            self._set_preview(image_id, path)
        finally:
            self.active_jobs.discard(job)

    def _preview_job_failed(self, job: ThumbnailJob, image_id: int, error: str) -> None:
        try:
            self._preview_failed(image_id, error)
        finally:
            self.active_jobs.discard(job)

    def _set_preview(self, image_id: int, path: Path, temporary: bool = False) -> None:
        if image_id != self.current_image_id:
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            if not temporary:
                self._preview_failed(image_id, "Could not read cached preview")
            return
        preserve_zoom = self.current_pixmap is not None and not temporary
        self.original_pixmap = pixmap
        self.current_pixmap = pixmap
        self._apply_adjustments(preserve_zoom=preserve_zoom)

    def _preview_failed(self, image_id: int, error: str) -> None:
        if image_id != self.current_image_id:
            return
        # Keep the quick thumbnail if it was already displayed.
        if self.current_pixmap and not self.current_pixmap.isNull():
            self.image.setToolTip(f"High-resolution preview failed: {error}")
            return
        self.current_pixmap = None
        self.original_pixmap = None
        self.image_scroll.clear_image("Could not load image")
        self.image.setToolTip(error)

    def _schedule_adjustment(self) -> None:
        self.brightness_value.setText(f"{self.brightness.value()}%")
        self.contrast_value.setText(f"{self.contrast.value()}%")
        self.gamma_value.setText(f"{self.gamma.value() / 100:.2f}")
        self.adjustment_timer.start()

    def _reset_adjustments(self, render: bool = True) -> None:
        for slider, value in ((self.brightness, 100), (self.contrast, 100), (self.gamma, 100)):
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
        self.brightness_value.setText("100%")
        self.contrast_value.setText("100%")
        self.gamma_value.setText("1.00")
        if render:
            self._apply_adjustments()

    def _apply_adjustments(self, preserve_zoom: bool = True) -> None:
        if not self.original_pixmap or self.original_pixmap.isNull() or self._showing_original:
            return
        if self.brightness.value() == self.contrast.value() == self.gamma.value() == 100:
            adjusted = self.original_pixmap
        else:
            image = self.original_pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            ptr = image.bits()
            raw = bytes(ptr[: image.sizeInBytes()])
            pil = Image.frombytes("RGBA", (image.width(), image.height()), raw)
            pil = ImageEnhance.Brightness(pil).enhance(self.brightness.value() / 100)
            pil = ImageEnhance.Contrast(pil).enhance(self.contrast.value() / 100)
            gamma = self.gamma.value() / 100
            if abs(gamma - 1.0) > 0.001:
                inv = 1.0 / gamma
                table = [min(255, round((i / 255) ** inv * 255)) for i in range(256)]
                alpha = pil.getchannel("A")
                rgb = pil.convert("RGB").point(table * 3)
                rgb.putalpha(alpha)
                pil = rgb
            data = pil.tobytes("raw", "RGBA")
            qimage = QImage(data, pil.width, pil.height, pil.width * 4, QImage.Format.Format_RGBA8888).copy()
            adjusted = QPixmap.fromImage(qimage)
        self.current_pixmap = adjusted
        self.image_scroll.set_image(adjusted, preserve_zoom=preserve_zoom)

    def _show_original_image(self) -> None:
        if self.original_pixmap:
            self._showing_original = True
            self.image_scroll.set_image(self.original_pixmap, preserve_zoom=True)

    def _show_adjusted_image(self) -> None:
        self._showing_original = False
        self._apply_adjustments(preserve_zoom=True)

    def _change_zoom(self, multiplier: float) -> None:
        self.image_scroll.zoom_by(multiplier)

    def _reset_zoom(self) -> None:
        self.image_scroll.fit_image()

    def _zoom_changed(self, factor: float) -> None:
        self.zoom_factor = factor
        self._update_zoom_label()

    def _update_zoom_label(self) -> None:
        self.zoom_label.setText(f"{round(self.zoom_factor * 100)}%")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ZooScan Validator")
        self.resize(1100, 760)
        self.setMinimumSize(760, 520)
        self.db: ValidationDatabase | None = None
        self.project_dir: Path | None = None
        self.reviewer = ""
        self.current_folder = ""
        self.current_page = 0
        self.batch_page_size = DEFAULT_PAGE_SIZE
        self.class_shortcuts: dict[str, str] = {}
        self.shortcut_actions: list[QAction] = []
        self.settings = QSettings("ZooScan", "ZooScan Validator")

        toolbar = QToolBar()
        self.addToolBar(toolbar)
        open_action = QAction("Open prediction folder", self)
        undo_action = QAction("Undo", self)
        export_action = QAction("Export validated dataset", self)
        refresh_action = QAction("Refresh", self)
        toolbar.addAction(open_action)
        toolbar.addAction(undo_action)
        toolbar.addAction(export_action)
        toolbar.addAction(refresh_action)
        open_action.triggered.connect(self.open_project)
        undo_action.triggered.connect(self.undo)
        export_action.triggered.connect(self.export)
        refresh_action.triggered.connect(self.refresh)

        self.folder_list = QListWidget()
        self.folder_list.currentItemChanged.connect(self._folder_item_changed)
        self.stack = QStackedWidget()
        self.batch = BatchView(self.handle_decision, self.open_single_image)
        self.single = SingleView(self.handle_decision)
        self.batch.page_requested.connect(self.load_batch_page)
        self.batch.page_size_changed.connect(self.change_batch_page_size)
        self.batch.undo_requested.connect(self.undo)
        self.single.undo_requested.connect(self.undo)
        self.single.navigation_requested.connect(self.navigate_single)
        self.stack.addWidget(self.batch)
        self.stack.addWidget(self.single)

        side = QWidget()
        side.setMinimumWidth(200)
        side.setMaximumWidth(340)
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(QLabel("Prediction folders"))
        side_layout.addWidget(self.folder_list, 1)
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setMinimumHeight(170)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        self.summary = QLabel("Open a prediction folder to begin.")
        self.summary.setWordWrap(True)
        self.legend = QLabel("Status:  ✓ validated   • assigned   ? unassigned   ! rejected\nColored frame: current assigned/predicted group\nBlue background: selected")
        self.legend.setWordWrap(True)
        self.shortcuts_label = QLabel("Class shortcuts appear after opening a project.")
        self.shortcuts_label.setWordWrap(True)
        details_layout.addWidget(self.summary)
        details_layout.addWidget(QLabel("Legend"))
        details_layout.addWidget(self.legend)
        details_layout.addWidget(QLabel("Keyboard shortcuts"))
        details_layout.addWidget(self.shortcuts_label)
        details_layout.addStretch(1)
        details_scroll.setWidget(details)
        side_layout.addWidget(details_scroll)

        splitter = QSplitter()
        splitter.addWidget(side)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([240, 860])
        splitter.setChildrenCollapsible(True)
        self.setCentralWidget(splitter)
        self._setup_review_shortcuts()

    def _setup_review_shortcuts(self) -> None:
        mappings = [
            ("Space", lambda: self._review_action("accept_suggested")),
            ("Return", lambda: self._review_action("accept_suggested")),
            ("R", lambda: self._review_action("rejected")),
            ("S", lambda: self._review_action("skipped")),
            (QKeySequence.StandardKey.Undo, self.undo),
            (QKeySequence.StandardKey.SelectAll, self._select_all_visible),
            ("Backspace", self.undo),
            ("Left", lambda: self.single._move(-1)),
            ("Right", lambda: self.single._move(1)),
            ("Escape", self._escape_action),
        ]
        for sequence, callback in mappings:
            action = QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(callback)
            self.addAction(action)

    def _select_all_visible(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            return
        if self.stack.currentWidget() is self.batch:
            self.batch.select_all_visible()

    def _escape_action(self) -> None:
        if self.stack.currentWidget() is self.single:
            self.return_to_batch()
        else:
            self.batch.clear_selection()

    def _review_action(self, action: str) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            return
        if self.stack.currentWidget() is self.batch:
            ids = self.batch.selected_ids()
            if not ids:
                self.statusBar().showMessage("Select one or more active thumbnails first.", 3000)
                return
            self.handle_decision(ids, action, None, "batch")
        else:
            self.single._decide(action)

    def _install_class_shortcuts(self) -> None:
        for action in self.shortcut_actions:
            self.removeAction(action)
            action.deleteLater()
        self.shortcut_actions.clear()
        self.class_shortcuts.clear()
        if not self.db:
            return
        classes = self.db.classes()
        lower_lookup = {name.lower(): name for name in classes}
        used_classes: set[str] = set()

        for key, preferred in PREFERRED_CLASS_SHORTCUTS.items():
            match = lower_lookup.get(preferred.lower())
            if match and match not in used_classes:
                self.class_shortcuts[key] = match
                used_classes.add(match)

        for sequence, preferred in PREFERRED_MODIFIED_SHORTCUTS.items():
            match = lower_lookup.get(preferred.lower())
            if match and match not in used_classes:
                self.class_shortcuts[sequence] = match
                used_classes.add(match)

        for key, class_name in sorted(self.class_shortcuts.items()):
            action = QAction(self)
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(lambda checked=False, c=class_name: self.apply_class_shortcut(c))
            self.addAction(action)
            self.shortcut_actions.append(action)

        mapping_text = "\n".join(f"{key} → {name}" for key, name in self.class_shortcuts.items())
        self.shortcuts_label.setText(
            mapping_text + "\n\nSelection: click selects one; ⌘/Ctrl-click toggles; Shift-click selects a range across rows; drag empty space for rectangle selection; ⌘/Ctrl+A selects all visible; Esc clears selection. Double-click opens single view; Esc there returns to batch. Class keys affect the current image in single view or selected images in batch."
        )

    def apply_class_shortcut(self, class_name: str) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            return  # typing in a search/reviewer field must never classify an image
        if self.stack.currentWidget() is self.batch:
            if not self.batch.apply_class_shortcut(class_name):
                self.statusBar().showMessage("Select one or more thumbnails first.", 3000)
        else:
            self.single.apply_class_shortcut(class_name)

    def open_project(self) -> None:
        remembered = str(self.settings.value("last_prediction_folder", "") or "")
        start_dir = remembered if remembered and Path(remembered).exists() else ""
        source = QFileDialog.getExistingDirectory(self, "Choose ZooScan prediction folder", start_dir)
        if not source:
            return
        source_path = Path(source)
        self.settings.setValue("last_prediction_folder", str(source_path))
        project_dir = source_path.parent / f"{source_path.name}_validation"
        project_dir.mkdir(exist_ok=True)
        database_path = project_dir / "validation.sqlite"
        existing_project = database_path.exists() and database_path.stat().st_size > 0
        if self.db:
            self._save_view_state()
            self.db.close()
        self.db = ValidationDatabase(database_path)
        self.project_dir = project_dir
        stored_reviewer = self.db.get_project_value("reviewer") if existing_project else None
        if stored_reviewer:
            reviewer = stored_reviewer
        else:
            reviewer, ok = self._ask_reviewer()
            if not ok:
                self.db.close()
                self.db = None
                return
        self.reviewer = reviewer
        self.batch.configure_cache(project_dir / "thumbnail_cache")
        self.single.configure_cache(project_dir / "thumbnail_cache")
        self.db.set_project_value("source_root", str(source_path))
        self.db.set_project_value("reviewer", reviewer)
        # Existing projects resume immediately without rescanning thousands of files.
        added = 0 if existing_project and self.db.counts().get("total", 0) else self.db.import_images(discover_images(source_path))
        self.folder_list.clear()
        for folder in self.db.source_folders():
            item = QListWidgetItem(folder)
            item.setData(Qt.ItemDataRole.UserRole, folder)
            self.folder_list.addItem(item)
        self._install_class_shortcuts()
        if self.folder_list.count():
            saved_folder = self.db.get_project_value("current_folder") or ""
            saved_page = int(self.db.get_project_value("current_page") or 0)
            saved_page_size = int(self.db.get_project_value("batch_page_size") or DEFAULT_PAGE_SIZE)
            if saved_page_size not in {0, 120, 500, 1000}:
                saved_page_size = DEFAULT_PAGE_SIZE
            self.batch_page_size = saved_page_size
            self.batch.set_page_size(saved_page_size)
            row = 0
            for i in range(self.folder_list.count()):
                if self.folder_list.item(i).data(Qt.ItemDataRole.UserRole) == saved_folder:
                    row = i
                    break
            self.current_page = saved_page
            self.folder_list.blockSignals(True)
            self.folder_list.setCurrentRow(row)
            self.folder_list.blockSignals(False)
            selected_folder = str(self.folder_list.item(row).data(Qt.ItemDataRole.UserRole))
            self.current_folder = selected_folder
            self.stack.setCurrentWidget(self.batch)
            self.load_batch_page(saved_page)
            self.refresh_summary()
        message = "Resumed existing validation project." if existing_project else f"Created project; added {added} images."
        self.statusBar().showMessage(message, 5000)

    def _ask_reviewer(self) -> tuple[str, bool]:
        dialog = QDialog(self)
        dialog.setWindowTitle("Reviewer")
        layout = QFormLayout(dialog)
        name = QLineEdit()
        name.setPlaceholderText("Student name or initials")
        button = QPushButton("Continue")
        layout.addRow("Reviewer", name)
        layout.addRow(button)
        button.clicked.connect(dialog.accept)
        ok = dialog.exec() == QDialog.DialogCode.Accepted and bool(name.text().strip())
        return name.text().strip(), ok

    def _folder_item_changed(self, current: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if current is None:
            return
        source_class = current.data(Qt.ItemDataRole.UserRole) or current.text()
        self.folder_changed(str(source_class))

    def folder_changed(self, source_class: str) -> None:
        if not self.db or not source_class:
            return
        self.current_folder = source_class
        self.current_page = 0
        # Never carry a potentially dangerous “All”/large page into another class.
        # Set the model and combo silently, then load exactly one 120-image page.
        self.batch_page_size = DEFAULT_PAGE_SIZE
        self.batch.set_page_size(DEFAULT_PAGE_SIZE)
        self.db.set_project_value("batch_page_size", str(DEFAULT_PAGE_SIZE))
        self.load_batch_page(0)
        self.stack.setCurrentWidget(self.batch)
        self._save_view_state()

    def load_batch_page(self, page: int) -> None:
        if not self.db or not self.current_folder:
            return
        total = self.db.folder_item_count(self.current_folder, include_done=True)
        limit = total if self.batch_page_size == 0 else self.batch_page_size
        limit = max(1, limit)
        max_page = 0 if self.batch_page_size == 0 else max(0, math.ceil(total / limit) - 1)
        self.current_page = max(0, min(page, max_page))
        items = self.db.items_for_folder_page(
            self.current_folder, limit, self.current_page * limit, include_done=True
        )
        self.batch.load_page(items, self.current_folder, self.current_page, total)
        self._save_view_state()

    def change_batch_page_size(self, page_size: int) -> None:
        self.batch_page_size = page_size
        self.current_page = 0
        if self.db:
            self.db.set_project_value("batch_page_size", str(page_size))
        if self.current_folder:
            self.load_batch_page(0)

    def _next_single_image_id(self, changed_ids: list[int]) -> int | None:
        current = self.single.current_item()
        if not current or not self.db:
            return None
        next_item = self.db.next_actionable_item(current.source_class, current.id, changed_ids)
        return next_item.id if next_item else current.id

    def handle_decision(self, ids: list[int], action: str, selected_class: str | None, mode: str) -> None:
        if not self.db or not ids:
            return
        next_single_id = self._next_single_image_id(ids) if mode == "single" else None
        if action == "remove_validation":
            # Return to the unreviewed state and keep the image open for correction.
            self.db.apply_decision(ids, "pending", None, self.reviewer, mode)
            self.refresh(single_start_id=ids[0] if mode == "single" else None)
            return
        if action == "choose":
            chooser = ClassChooser(self.db.classes(), self)
            if chooser.exec() != QDialog.DialogCode.Accepted or not chooser.selected_class:
                return
            selected_class = chooser.selected_class
            status = "reclassified"
        elif action == "class_shortcut":
            status = "reclassified"
        elif action == "accept_suggested":
            groups: dict[str, list[int]] = {}
            for item in self.db.items_by_ids(ids):
                groups.setdefault(item.suggested_class, []).append(item.id)
            for class_name, group_ids in groups.items():
                self.db.apply_decision(group_ids, "accepted", class_name, self.reviewer, mode)
            self.refresh(single_start_id=next_single_id)
            return
        elif action == "rejected":
            status = "rejected"
            selected_class = None
        elif action == "skipped":
            status = "skipped"
            selected_class = None
        else:
            return

        if len(ids) > 10:
            answer = QMessageBox.question(
                self, "Confirm batch action", f"Apply this action to {len(ids)} images?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.db.apply_decision(ids, status, selected_class, self.reviewer, mode)
        self.refresh(single_start_id=next_single_id)

    def open_single_image(self, image_id: int) -> None:
        """Open the double-clicked batch image in the full single-image reviewer."""
        if not self.db or not self.current_folder:
            return
        self.batch.last_active_image_id = image_id
        item = self.db.item_by_id(image_id)
        if not item:
            return
        self.single.load_items([item], image_id)
        self.stack.setCurrentWidget(self.single)
        self.single.setFocus(Qt.FocusReason.OtherFocusReason)

    def navigate_single(self, direction: int) -> None:
        if not self.db:
            return
        current = self.single.current_item()
        if not current:
            return
        item = self.db.adjacent_item(current.source_class, current.id, direction)
        if item:
            self.single.load_items([item], item.id)

    def return_to_batch(self) -> None:
        """Close single-image review while preserving the existing batch grid state."""
        if self.stack.currentWidget() is not self.single:
            return
        current = self.single.current_item()
        if current and current.id in self.batch.tiles:
            self.batch.last_active_image_id = current.id
        self.stack.setCurrentWidget(self.batch)
        self.batch.setFocus(Qt.FocusReason.OtherFocusReason)

    def undo(self) -> None:
        if not self.db:
            return
        count = self.db.undo_last()
        self.statusBar().showMessage(f"Undid {count} image decision(s).", 4000)
        self.refresh()

    def refresh(self, single_start_id: int | None = None) -> None:
        if not self.db or not self.current_folder:
            return
        if self.stack.currentWidget() is self.batch:
            self.load_batch_page(self.current_page)
        else:
            if single_start_id is None and self.single.current_item():
                single_start_id = self.single.current_item().id
            if single_start_id is not None:
                item = self.db.item_by_id(single_start_id)
                if item:
                    self.single.load_items([item], item.id)
        self.refresh_summary()

    def refresh_summary(self) -> None:
        if not self.db:
            return
        counts = self.db.counts()
        folder_counts = self.db.all_folder_status_counts()
        for i in range(self.folder_list.count()):
            item = self.folder_list.item(i)
            folder = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
            fc = folder_counts.get(folder, {"total": 0, "actionable": 0})
            prefix = "✓ " if fc.get("actionable", 0) == 0 and fc.get("total", 0) else ""
            item.setText(f"{prefix}{folder} ({fc.get('actionable', 0)}/{fc.get('total', 0)} left)")
            if prefix:
                item.setForeground(QColor("#888888"))
            else:
                item.setForeground(QColor())
        self.summary.setText("\n".join([
            f"Total: {counts.get('total', 0)}",
            f"Pending: {counts.get('pending', 0)}",
            f"Accepted: {counts.get('accepted', 0)}",
            f"Reclassified: {counts.get('reclassified', 0)}",
            f"Rejected: {counts.get('rejected', 0)}",
            f"Skipped: {counts.get('skipped', 0)}",
        ]))

    def _save_view_state(self) -> None:
        if not self.db:
            return
        if self.current_folder:
            self.db.set_project_value("current_folder", self.current_folder)
        self.db.set_project_value("current_page", str(self.current_page))
        self.db.set_project_value("batch_page_size", str(self.batch_page_size))

    def closeEvent(self, event) -> None:
        self._save_view_state()
        if self.db:
            self.db.close()
            self.db = None
        super().closeEvent(event)

    def export(self) -> None:
        if not self.db or not self.project_dir:
            return
        target = QFileDialog.getExistingDirectory(self, "Choose export parent folder", str(self.project_dir))
        if not target:
            return
        output = Path(target) / "validated"
        copied, missing = export_validated_dataset(self.db, output)
        QMessageBox.information(
            self, "Export complete",
            f"Copied {copied} images to:\n{output}\n\nMissing source files: {missing}\n"
            "A validation.csv file was also written."
        )


def _resource_path(name: str) -> Path:
    import sys
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return root / "resources" / name

def run_app() -> None:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("ZooScan Validator")
    icon_path = _resource_path("ZooScanValidator.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    app.exec()

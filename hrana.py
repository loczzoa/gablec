import os
import re
import threading
import tempfile
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup, Tag

import tkinter as tk
from tkinter import ttk, messagebox

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import HRFlowable
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    KeepTogether,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

# NEW: Unicode font embedding for č/ć/ž/š/đ
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont


URL = "https://rajnglica.com/menu-2/"
DATE_RE = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")


@dataclass
class MenuItem:
    title: str
    description: str = ""


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def extract_date_from_heading(text: str) -> Optional[str]:
    m = DATE_RE.search(text or "")
    return m.group(1) if m else None


def scrape_menus(url: str) -> Dict[str, List[MenuItem]]:
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()

    soup = BeautifulSoup(r.text, "html.parser")

    headings: List[Tag] = []
    for h in soup.find_all(re.compile(r"^h[1-6]$")):
        d = extract_date_from_heading(h.get_text(" ", strip=True))
        if d:
            headings.append(h)

    menus: Dict[str, List[MenuItem]] = {}

    for h in headings:
        heading_text = h.get_text(" ", strip=True)
        date_str = extract_date_from_heading(heading_text)
        if not date_str:
            continue

        items: List[MenuItem] = []

        # Walk forward until next date heading
        for el in h.next_elements:
            if isinstance(el, Tag) and el.name and re.match(r"^h[1-6]$", el.name):
                if extract_date_from_heading(el.get_text(" ", strip=True)):
                    break

            if isinstance(el, Tag) and el.name == "li":
                h3 = el.find("h3")
                if not h3:
                    continue

                title = clean(h3.get_text(" ", strip=True))
                full_text = clean(el.get_text(" ", strip=True))
                desc = clean(full_text.replace(title, "", 1))

                if title and title.lower() != "image: menu item":
                    items.append(MenuItem(title=title, description=desc))

        menus[date_str] = items

    return menus


def open_in_default_viewer(path: str) -> None:
    """Open file in OS default app."""
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)
    except Exception as e:
        raise RuntimeError(f"Could not open preview: {e}")


def _register_unicode_fonts():
    """
    Register DejaVu Sans fonts (supports Croatian č/ć/ž/š/đ).
    Expects TTF files next to this script:
      - DejaVuSans.ttf
      - DejaVuSans-Bold.ttf
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    regular = os.path.join(base_dir, "DejaVuSans.ttf")
    bold = os.path.join(base_dir, "DejaVuSans-Bold.ttf")

    if not os.path.exists(regular) or not os.path.exists(bold):
        raise FileNotFoundError(
            "Missing Unicode fonts.\n\n"
            "Place these files next to the script:\n"
            "  - DejaVuSans.ttf\n"
            "  - DejaVuSans-Bold.ttf\n"
        )

    # Register once
    try:
        pdfmetrics.getFont("DejaVuSans")
        pdfmetrics.getFont("DejaVuSans-Bold")
        return
    except Exception:
        pass

    pdfmetrics.registerFont(TTFont("DejaVuSans", regular))
    pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", bold))


def export_menu_to_pdf(date_str: str, items: List[MenuItem], save_path: str):
    """
    Exports the menu for a selected date into a clean A4 PDF (preview-friendly).
    - Croatian characters via DejaVuSans
    - Title line uppercase
    - Description unchanged
    - Adds a full-width separator line ABOVE each menu title (margin-to-margin)
    - No footer
    """
    _register_unicode_fonts()

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "TitleCustom",
        parent=styles["Title"],
        fontName="DejaVuSans-Bold",
        fontSize=17,
        leading=21,
        spaceAfter=8,
        textColor=colors.HexColor("#111111"),
    )

    meta_style = ParagraphStyle(
        "Meta",
        parent=styles["Normal"],
        fontName="DejaVuSans",
        fontSize=9.0,
        leading=12.5,
        textColor=colors.HexColor("#444444"),
        spaceAfter=10,
    )

    item_title_style = ParagraphStyle(
        "ItemTitle",
        parent=styles["Heading3"],
        fontName="DejaVuSans-Bold",
        fontSize=10.3,
        leading=13,
        textColor=colors.HexColor("#111111"),
        spaceAfter=2,
    )

    item_desc_style = ParagraphStyle(
        "ItemDesc",
        parent=styles["BodyText"],
        fontName="DejaVuSans",
        fontSize=9.2,
        leading=12.0,
        textColor=colors.HexColor("#222222"),
        spaceAfter=0,
    )

    doc = SimpleDocTemplate(
        save_path,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Rajnglica Menu {date_str}",
        author="Menu Viewer",
    )

    def _on_page(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawRightString(
            A4[0] - doc_obj.rightMargin,
            10 * mm,
            f"Page {doc_obj.page}",
        )
        canvas.restoreState()

    story = []
    story.append(Paragraph("Rajnglica - 01 6646 339 /  099 663 0340", title_style))
    story.append(Paragraph(f"Datum: <b>{date_str}</b>", meta_style))
    story.append(Spacer(1, 2 * mm))

    if not items:
        story.append(Paragraph("No menu items listed for this date.", meta_style))
    else:
        for idx, it in enumerate(items, 1):
            block = []

            # FULL-WIDTH separator line (from margin to margin)
            block.append(
                HRFlowable(
                    width="100%",
                    thickness=1,
                    color=colors.HexColor("#222222"),
                    spaceBefore=0,
                    spaceAfter=6,
                    lineCap="round",
                )
            )

            title_upper = (it.title or "").upper()
            block.append(Paragraph(f"{idx}. {title_upper}", item_title_style))

            if it.description:
                block.append(Paragraph(it.description, item_desc_style))

            # spacing between items (keeps it breathable)
            block.append(Spacer(1, 6 * mm))

            story.append(KeepTogether(block))

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)


class App(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Rajnglica Menu Viewer")
        self.geometry("1020x650")
        self.minsize(900, 540)

        self.menus: Dict[str, List[MenuItem]] = {}
        self.all_dates_sorted: List[str] = []
        self.filtered_dates: List[str] = []
        self.current_date: Optional[str] = None

        self._build_style()
        self._build_ui()

        self.refresh()

    def _build_style(self):
        style = ttk.Style(self)
        for candidate in ("vista", "xpnative", "clam"):
            if candidate in style.theme_names():
                style.theme_use(candidate)
                break

        style.configure("TButton", padding=(10, 6))
        style.configure("TEntry", padding=(6, 6))
        style.configure("Title.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 10))
        style.configure("Status.TLabel", font=("Segoe UI", 9))

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self, padding=(12, 10))
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(4, weight=1)

        ttk.Label(toolbar, text="Rajnglica Menu", style="Title.TLabel").grid(row=0, column=0, sticky="w")

        self.btn_refresh = ttk.Button(toolbar, text="Refresh", command=self.refresh)
        self.btn_refresh.grid(row=0, column=1, padx=(10, 6))

        self.btn_today = ttk.Button(toolbar, text="Today", command=self.select_today)
        self.btn_today.grid(row=0, column=2, padx=(0, 6))

        self.btn_preview = ttk.Button(toolbar, text="Preview PDF", command=self.preview_selected_pdf, state="disabled")
        self.btn_preview.grid(row=0, column=3, padx=(0, 10))

        ttk.Label(toolbar, text="Filter:", style="Sub.TLabel").grid(row=0, column=5, padx=(0, 6), sticky="e")
        self.var_filter = tk.StringVar()
        self.entry_filter = ttk.Entry(toolbar, textvariable=self.var_filter, width=24)
        self.entry_filter.grid(row=0, column=6, sticky="e")
        self.entry_filter.bind("<KeyRelease>", lambda e: self.apply_filter())

        main = ttk.Frame(self, padding=(12, 0, 12, 10))
        main.grid(row=1, column=0, sticky="nsew")
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)

        left = ttk.Frame(main)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        left.rowconfigure(1, weight=1)

        ttk.Label(left, text="Dates found", style="Sub.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))

        self.list_dates = tk.Listbox(
            left,
            height=18,
            activestyle="none",
            exportselection=False,
            borderwidth=0,
            highlightthickness=1,
        )
        self.list_dates.grid(row=1, column=0, sticky="ns")

        sb_dates = ttk.Scrollbar(left, orient="vertical", command=self.list_dates.yview)
        sb_dates.grid(row=1, column=1, sticky="ns")
        self.list_dates.config(yscrollcommand=sb_dates.set)
        self.list_dates.bind("<<ListboxSelect>>", self.on_date_selected)

        right = ttk.Frame(main)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        self.lbl_selected = ttk.Label(right, text="Select a date to view the menu", style="Title.TLabel")
        self.lbl_selected.grid(row=0, column=0, sticky="w", pady=(0, 8))

        self.txt_menu = tk.Text(
            right,
            wrap="word",
            borderwidth=0,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        self.txt_menu.grid(row=1, column=0, sticky="nsew")

        sb_menu = ttk.Scrollbar(right, orient="vertical", command=self.txt_menu.yview)
        sb_menu.grid(row=1, column=1, sticky="ns")
        self.txt_menu.config(yscrollcommand=sb_menu.set)
        self.txt_menu.config(state="disabled")

        status = ttk.Frame(self, padding=(12, 6))
        status.grid(row=2, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)

        self.var_status = tk.StringVar(value="Ready.")
        ttk.Label(status, textvariable=self.var_status, style="Status.TLabel").grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(status, mode="indeterminate", length=180)
        self.progress.grid(row=0, column=1, sticky="e")

    def set_status(self, text: str):
        self.var_status.set(text)

    def set_loading(self, loading: bool):
        if loading:
            self.progress.start(10)
            self.btn_refresh.config(state="disabled")
            self.btn_today.config(state="disabled")
            self.btn_preview.config(state="disabled")
            self.entry_filter.config(state="disabled")
            self.set_status("Loading menus from website…")
        else:
            self.progress.stop()
            self.btn_refresh.config(state="normal")
            self.btn_today.config(state="normal")
            self.entry_filter.config(state="normal")
            self.btn_preview.config(state=("normal" if self.current_date else "disabled"))

    def refresh(self):
        def worker():
            try:
                menus = scrape_menus(URL)
                if not menus:
                    raise RuntimeError("No dated menus found. Page layout might have changed.")

                dates_sorted = sorted(menus.keys(), key=lambda d: datetime.strptime(d, "%d.%m.%Y"))
                self.after(0, lambda: self._apply_new_data(menus, dates_sorted))
            except Exception as e:
                self.after(0, lambda: self._handle_error(e))

        self.set_loading(True)
        threading.Thread(target=worker, daemon=True).start()

    def _apply_new_data(self, menus: Dict[str, List[MenuItem]], dates_sorted: List[str]):
        self.menus = menus
        self.all_dates_sorted = dates_sorted
        self.current_date = None
        self.apply_filter()

        self.set_loading(False)
        self.set_status(f"Loaded {len(self.all_dates_sorted)} dates.")
        if not self.select_today():
            if self.filtered_dates:
                self.select_date_by_index(0)

    def _handle_error(self, err: Exception):
        self.set_loading(False)
        self.set_status("Failed to load menus.")
        messagebox.showerror("Error", f"Could not load/parse the page:\n\n{err}")

    def apply_filter(self):
        q = self.var_filter.get().strip().lower()

        if not q:
            self.filtered_dates = list(self.all_dates_sorted)
        else:
            self.filtered_dates = [d for d in self.all_dates_sorted if q in d.lower()]

        self.list_dates.delete(0, "end")
        for d in self.filtered_dates:
            self.list_dates.insert("end", d)

        self.current_date = None
        self.btn_preview.config(state="disabled")
        self.lbl_selected.config(text="Select a date to view the menu")
        self._write_menu_text("")
        self.set_status(f"Showing {len(self.filtered_dates)} of {len(self.all_dates_sorted)} dates.")

    def select_date_by_index(self, idx: int):
        if idx < 0 or idx >= len(self.filtered_dates):
            return
        self.list_dates.selection_clear(0, "end")
        self.list_dates.selection_set(idx)
        self.list_dates.see(idx)
        self.show_menu_for_date(self.filtered_dates[idx])

    def select_today(self) -> bool:
        today = datetime.now().strftime("%d.%m.%Y")
        if self.var_filter.get().strip():
            self.var_filter.set("")
            self.apply_filter()

        if today in self.filtered_dates:
            idx = self.filtered_dates.index(today)
            self.select_date_by_index(idx)
            return True
        return False

    def on_date_selected(self, _event=None):
        sel = self.list_dates.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx < 0 or idx >= len(self.filtered_dates):
            return
        self.show_menu_for_date(self.filtered_dates[idx])

    def show_menu_for_date(self, date_str: str):
        self.current_date = date_str
        self.btn_preview.config(state="normal")

        items = self.menus.get(date_str, [])
        self.lbl_selected.config(text=f"Menu for {date_str}")

        if not items:
            self._write_menu_text("(No menu items listed for this date — could be a notice day.)")
            return

        # GUI: keep original case (you asked uppercase only in PDF title line)
        lines = []
        for i, it in enumerate(items, 1):
            lines.append(f"{i}. {it.title}")
            if it.description:
                lines.append(f"   {it.description}")
            lines.append("")

        self._write_menu_text("\n".join(lines).rstrip())
        self.set_status(f"Selected {date_str}. Ready to preview PDF.")

    def preview_selected_pdf(self):
        if not self.current_date:
            messagebox.showinfo("Preview PDF", "Please select a date first.")
            return

        date_str = self.current_date
        items = self.menus.get(date_str, [])

        try:
            tmp = tempfile.NamedTemporaryFile(prefix="rajnglica_menu_", suffix=".pdf", delete=False)
            tmp_path = tmp.name
            tmp.close()

            export_menu_to_pdf(date_str, items, tmp_path)
            open_in_default_viewer(tmp_path)

            self.set_status("PDF preview opened (temporary file).")
        except Exception as e:
            messagebox.showerror("Preview failed", f"Could not preview PDF:\n\n{e}")

    def _write_menu_text(self, text: str):
        self.txt_menu.config(state="normal")
        self.txt_menu.delete("1.0", "end")
        self.txt_menu.insert("1.0", text)
        self.txt_menu.config(state="disabled")


if __name__ == "__main__":
    app = App()
    app.mainloop()

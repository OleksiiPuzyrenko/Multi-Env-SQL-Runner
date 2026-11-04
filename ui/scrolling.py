"""Scrollbars that show only when needed, and a Treeview that scrolls sideways instead of crushing columns."""
from __future__ import annotations

from tkinter import ttk


class AutoScrollbar(ttk.Scrollbar):
    """A grid-placed scrollbar that hides while everything fits."""

    def set(self, first, last) -> None:
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.grid_remove()
        else:
            self.grid()
        super().set(first, last)


def scrolled_tree(parent, **tree_options) -> tuple[ttk.Frame, ttk.Treeview]:
    """(frame, tree): a Treeview with vertical and horizontal AutoScrollbars. Place the frame, not the tree."""
    box = ttk.Frame(parent)
    tree = ttk.Treeview(box, **tree_options)
    yscroll = AutoScrollbar(box, orient="vertical", command=tree.yview)
    xscroll = AutoScrollbar(box, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")
    xscroll.grid(row=1, column=0, sticky="ew")
    box.rowconfigure(0, weight=1)
    box.columnconfigure(0, weight=1)
    return box, tree


def column_widths(tree: ttk.Treeview) -> dict[str, int]:
    """Every column's current width, the tree column (#0) included."""
    return {column: int(tree.column(column, "width")) for column in ("#0", *tree.cget("columns"))}


def apply_column_widths(tree: ttk.Treeview, widths: dict[str, int]) -> None:
    """Saved widths for the columns the tree has, never below a column's minimum."""
    known = ("#0", *tree.cget("columns"))
    for column, width in widths.items():
        if column in known:
            tree.column(column, width=max(width, int(tree.column(column, "minwidth"))))


def keep_min_widths(tree: ttk.Treeview) -> None:
    """Columns keep their set width as a minimum: a narrow window scrolls sideways instead of
    squeezing them (a Treeview shrinks stretchable columns, so it would otherwise never scroll)."""
    for column in ("#0", *tree.cget("columns")):
        tree.column(column, minwidth=tree.column(column, "width"))

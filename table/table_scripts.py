"""OOP Facade exposing modular InDesign ExtendScript table-fitting builders.

Delegates each table-processing responsibility to its single-purpose class while
preserving the module-level function API expected by table_fit_format and convert_to_pdf.
"""

try:
    from table_scripts_extra import *  # noqa: F401, F403
    from table_scripts_extra import _fast_js  # noqa: F401
    from table_flow_scripts import TableFlowScript
    from table_breakable_scripts import TableBreakableScript
    from table_cell_align_scripts import TableCellAlignScript
    from table_hyphenation_scripts import TableHyphenationScript
    from table_overset_guard_scripts import TableOversetGuardScript
    from table_stack_align_scripts import TableStackAlignScript
    from table_center_scripts import TableCenterScript
except ImportError:
    from .table_scripts_extra import *  # noqa: F401, F403
    from .table_scripts_extra import _fast_js  # noqa: F401
    from .table_flow_scripts import TableFlowScript
    from .table_breakable_scripts import TableBreakableScript
    from .table_cell_align_scripts import TableCellAlignScript
    from .table_hyphenation_scripts import TableHyphenationScript
    from .table_overset_guard_scripts import TableOversetGuardScript
    from .table_stack_align_scripts import TableStackAlignScript
    from .table_center_scripts import TableCenterScript


_flow_script = TableFlowScript()
_breakable_script = TableBreakableScript()
_cell_align_script = TableCellAlignScript()
_hyphenation_script = TableHyphenationScript()
_overset_guard_script = TableOversetGuardScript()
_stack_align_script = TableStackAlignScript()
_center_script = TableCenterScript()


def _break_poem_tables_js():
    return _flow_script.build_break_poem_tables()


def _split_multicolumn_list_rows_js():
    return _flow_script.build_split_multicolumn_list_rows()


def _fix_tables_and_breakable_js():
    return _breakable_script.build()


def _fix_vertical_js():
    return _flow_script.build_fix_vertical()


def _align_autogrow_cells_js():
    return _cell_align_script.build()


def _hyphenate_overset_cells_js():
    return _hyphenation_script.build()


def _fix_overset_cells_quick_js():
    return _overset_guard_script.build()


def _align_table_stacks_js():
    return _stack_align_script.build()


def _center_narrow_tables_js():
    return _center_script.build()

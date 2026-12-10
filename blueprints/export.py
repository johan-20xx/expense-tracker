"""CSV export of the signed-in user's expenses.

``csv_cell`` is applied to every cell of every row (including the header), so
cells beginning with ``=``, ``+``, ``-`` or ``@`` cannot be interpreted as
spreadsheet formulas when the download is opened.
"""

import csv
import io

from flask import Blueprint, Response, session

from db import query
from validators import csv_cell

from . import login_required

export_bp = Blueprint("export", __name__)

_EXPORT_SQL = (
    "SELECT title,amount,category,date,notes,location,who_paid "
    "FROM expenses WHERE user_id=%s ORDER BY date DESC"
)
_HEADER = ("Title", "Amount", "Category", "Date", "Notes", "Location", "Who Paid")


def _csv_row(values):
    return [csv_cell(value) for value in values]


@export_bp.route("/export")
@login_required
def export():
    rows = query(_EXPORT_SQL, (session["user_id"],))

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(_csv_row(_HEADER))
    for row in rows:
        writer.writerow(_csv_row(row))

    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=my_expenses.csv"},
    )

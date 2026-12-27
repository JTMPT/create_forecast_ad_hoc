"""
דוח HTML לכל תחזית אד הוק: הכלי "בודק תחזיות אד הוק" עם קובץ ה-For Approval של הריצה, ולצידו תוצאות הבקרות
של project_scenario_checks.

הדוח הוא קובץ אחד שנפתח בדפדפן בלי התקנה ובלי אינטרנט. הנתונים שמורים בתוך הקובץ ולא נשלחים לשום מקום.

שימוש (בסוף main, אחרי run_all_checks ולפני raise_if_errors):
    create_forecast_report(for_approval_path, checks_summary, checks_details, report_path, year)

בקרה חדשה שנוספת ל-project_scenario_checks מופיעה בדוח לבד, בלי שינוי כאן.
עדכון גרסה של הכלי: מחליפים את forecast_report_template.html בקובץ שנבנה מקוד המקור של הכלי.
"""
import base64
import inspect
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

import project_scenario_checks

TEMPLATE_PATH = Path(__file__).with_name('forecast_report_template.html')
RUN_DATA_MARK = '<!--RUN_DATA-->'
MAX_ROWS = 200     # שורות לכל בקרה בדוח. הרשימה המלאה נשמרת ב-checks_report
MAX_COLS = 8       # בקרה שמחזירה את כל עמודות התוצר מוצגת בקיצור


def _plain(value):
    # ערך של pandas/numpy -> ערך ש-JSON מכיר. ערך חסר או אינסופי -> None
    if hasattr(value, 'item'):
        value = value.item()
    if pd.api.types.is_scalar(value) and (pd.isna(value) or value in (float('inf'), float('-inf'))):
        return None
    if isinstance(value, float):
        return int(value) if value.is_integer() else round(value, 4)
    return value if isinstance(value, (int, str, bool)) else str(value)


def _row_problems(row):
    # מה לא תקין בשורה: העמודות הריקות והעמודות השליליות
    problems = []
    for col, value in row.items():
        if pd.isna(value):
            problems.append('{} (ריק)'.format(col))
        elif isinstance(_plain(value), (int, float)) and value < 0:
            problems.append('{} = {}'.format(col, _plain(value)))
    return ', '.join(problems)


def _compact(failed):
    # no_nulls, no_negatives, unique_taz מחזירות את כל עמודות התוצר - משאירים רק את מה שמסביר את הבעיה
    if len(failed.columns) <= MAX_COLS:
        return failed
    problems = failed.apply(_row_problems, axis=1)
    cols = [c for c in ('TAZ', 'sector', 'pop', 'hh_total', 'emp_tot') if c in failed.columns]
    if (problems == '').all():
        return failed[cols]
    return failed[cols[:2]].assign(problem=problems)


def _check_to_dict(row, details):
    failed = details.get(row['check'], pd.DataFrame())
    shown = _compact(failed.head(MAX_ROWS))
    return {'id': row['check'],
            'desc': row['description'],
            'sev': 'error' if row['severity'] == 'ERROR' else 'warning',
            'status': row['status'],
            'total': len(failed),
            'columns': [str(c) for c in shown.columns],
            'rows': [[_plain(v) for v in r] for r in shown.itertuples(index=False, name=None)]}


def _limits():
    # הספים שכתובים כרגע בקוד (tolerance, min_size...), כדי שההסברים בדוח יתאימו לקוד גם אם סף משתנה
    return {name: {p.name: _plain(p.default) for p in inspect.signature(func).parameters.values()
                   if isinstance(p.default, (int, float))}
            for name, func in vars(project_scenario_checks).items() if name.startswith('check_')}


def build_report_html(for_approval_path, summary, details, title, year=None):
    """מחזיר את ה-HTML של הדוח. אם קובץ ה-For Approval לא נקרא, הדוח נוצר רק עם הבקרות."""
    template = TEMPLATE_PATH.read_text(encoding='utf-8')
    if template.count(RUN_DATA_MARK) != 1:
        raise ValueError('forecast_report_template.html לא מתאים: צריך גרסה 1.12 ומעלה של הכלי')

    run = {'title': title,
           'created': datetime.now().strftime('%d.%m.%Y %H:%M'),
           'year': '' if year is None else str(_plain(year)),
           'file': Path(for_approval_path).name,
           'xlsx': None,
           'limits': _limits(),
           'checks': [_check_to_dict(row, details) for _, row in summary.iterrows()]}
    try:
        run['xlsx'] = base64.b64encode(Path(for_approval_path).read_bytes()).decode('ascii')
    except OSError as e:
        run['xlsxError'] = 'הקובץ {} לא נקרא ({})'.format(run['file'], type(e).__name__)

    # < מוחלף כדי שטקסט מהנתונים לא יוכל לסגור את תגית ה-script
    data = json.dumps(run, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    return template.replace(RUN_DATA_MARK, '<script type="application/json" id="runData">{}</script>'.format(data))


def create_forecast_report(for_approval_path, summary, details, report_path, year=None, open_report=True):
    """
    יוצר את דוח ה-HTML של התחזית, מעביר ל-OLD דוח קודם של אותה תחזית ואותה שנה, ופותח את החדש בדפדפן.
    תקלה ביצירת הדוח מודפסת ולא עוצרת את main, כדי ש-raise_if_errors תמיד ירוץ.

    Args:
        for_approval_path: קובץ האקסל של For Approval שנשמר בריצה הזו
        summary, details: מה שהחזירה run_all_checks
        report_path: הנתיב של הדוח החדש, בפורמט <תאריך>_<שם>.html
        year: שנת היעד של התחזית
        open_report: לפתוח את הדוח בדפדפן בסיום (רק ב-Windows)

    Returns:
        הנתיב של הדוח, או None אם הוא לא נוצר
    """
    report_path = Path(report_path)
    try:
        html = build_report_html(for_approval_path, summary, details, title=report_path.stem, year=year)

        from global_functions import archive_old_outputs
        report_path.parent.mkdir(parents=True, exist_ok=True)
        archive_old_outputs(
            base_dir=report_path.parent.parent,
            scenarios=[report_path.parent.name],
            extensions=('.html',),
            name_contains=report_path.name.split('_', 1)[-1],   # השם בלי התאריך - כולל השנה והגרסה
            match_basename_pattern=report_path.name,
        )
        report_path.write_text(html, encoding='utf-8')
    except Exception as e:
        print('[WARNING] דוח התחזית לא נוצר: {!r}'.format(e))
        return None

    print('דוח התחזית נשמר: {}'.format(report_path))
    if open_report and hasattr(os, 'startfile'):
        try:
            os.startfile(report_path)
        except OSError as e:
            print('[WARNING] הדוח נשמר אבל לא נפתח אוטומטית: {!r}'.format(e))
    return report_path

"""Text variables supported by the native runtime and live examples of them.

The screen saver formats dates and times with the *Windows regional
settings* of the user running it (GetDateFormatEx/GetTimeFormatEx with
LOCALE_NAME_USER_DEFAULT in native/runtime/src/main.cpp), not with the
language chosen in the editor. The examples below call the very same APIs
with the same flags, so what the editor shows is what the screen saver will
render on this computer.
"""

import ctypes
import getpass
import os
import socket
import sys
from datetime import datetime


# (variable, label). Labels are Portuguese source strings used as
# translation keys by the locale files.
AVAILABLE_VARIABLES = (
    ("{date}", "Data"),
    ("{time}", "Hora"),
    ("{time_seconds}", "Hora com segundos"),
    ("{date_time}", "Data e hora"),
    ("{day}", "Dia do mês"),
    ("{weekday}", "Dia da semana"),
    ("{month}", "Número do mês"),
    ("{month_name}", "Nome do mês"),
    ("{year}", "Ano"),
    ("{computer}", "Nome do computador"),
    ("{user}", "Usuário do Windows"),
)

_DATE_SHORTDATE = 0x00000001
_TIME_NOSECONDS = 0x00000002


class _SystemTime(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ushort)
        for name in (
            "wYear", "wMonth", "wDayOfWeek", "wDay",
            "wHour", "wMinute", "wSecond", "wMilliseconds",
        )
    ]


def _windows_formatters():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_date = kernel32.GetDateFormatEx
    get_date.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(_SystemTime),
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_wchar_p,
    ]
    get_date.restype = ctypes.c_int
    get_time = kernel32.GetTimeFormatEx
    get_time.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.POINTER(_SystemTime),
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int,
    ]
    get_time.restype = ctypes.c_int

    def date(moment, flags=0, pattern=None):
        buffer = ctypes.create_unicode_buffer(256)
        length = get_date(None, flags, ctypes.byref(moment), pattern, buffer, 256, None)
        return buffer.value if length > 1 else ""

    def time(moment, flags=0):
        buffer = ctypes.create_unicode_buffer(256)
        length = get_time(None, flags, ctypes.byref(moment), None, buffer, 256)
        return buffer.value if length > 1 else ""

    return date, time


def variable_examples(moment=None):
    """Return {variable: example} as the screen saver would render it now."""
    moment = moment or datetime.now()
    day = f"{moment.day:02d}"
    month = f"{moment.month:02d}"
    year = str(moment.year)

    date_text = time_text = seconds_text = weekday = month_name = ""
    if sys.platform == "win32":
        try:
            format_date, format_time = _windows_formatters()
            system_time = _SystemTime(
                moment.year, moment.month, (moment.weekday() + 1) % 7,
                moment.day, moment.hour, moment.minute, moment.second, 0,
            )
            date_text = format_date(system_time, _DATE_SHORTDATE)
            time_text = format_time(system_time, _TIME_NOSECONDS)
            seconds_text = format_time(system_time, 0)
            weekday = format_date(system_time, 0, "dddd")
            month_name = format_date(system_time, 0, "MMMM")
        except (OSError, AttributeError):
            pass

    if not date_text:
        # Other platforms (editing only): approximate with the Qt locale.
        from PySide2.QtCore import QDate, QLocale, QTime

        locale = QLocale.system()
        qdate = QDate(moment.year, moment.month, moment.day)
        qtime = QTime(moment.hour, moment.minute, moment.second)
        date_text = locale.toString(qdate, QLocale.ShortFormat)
        time_text = locale.toString(qtime, QLocale.ShortFormat)
        seconds_text = locale.toString(qtime, QLocale.LongFormat)
        weekday = locale.dayName(qdate.dayOfWeek())
        month_name = locale.monthName(moment.month)

    return {
        "{date}": date_text or f"{year}-{month}-{day}",
        "{time}": time_text or f"{moment.hour:02d}:{moment.minute:02d}",
        "{time_seconds}": seconds_text
        or f"{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}",
        "{date_time}": f"{date_text} {time_text}".strip(),
        "{day}": day,
        "{weekday}": weekday,
        "{month}": month,
        "{month_name}": month_name or month,
        "{year}": year,
        "{computer}": os.environ.get("COMPUTERNAME") or socket.gethostname(),
        "{user}": _user_name(),
    }


def _user_name():
    try:
        return getpass.getuser()
    except Exception:  # getpass raises varied errors when no user is set
        return ""


def render_variables(text, examples=None):
    examples = examples or variable_examples()
    for variable, value in examples.items():
        text = text.replace(variable, value)
    return text

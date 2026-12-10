"""화면(tkinter 한 창)."""
from __future__ import annotations

import logging
import os
import platform
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import models, paths, pipeline, schedule, sysinfo
from .devices import DeviceInfo, check_device, check_text, default_backend
from .recorder import LOOP_FILE, MIC_FILE, Recorder, new_meeting_folder

log = logging.getLogger("mrec")

LANG_CHOICES = [("자동(영어/한국어)", None), ("영어", "en"), ("한국어", "ko")]
MIC_CUT_CHOICES = [
    ("끔 (모든 소리)", None),
    ("약하게 (-50 dB)", -50.0),
    ("보통 (-40 dB, 기본)", -40.0),
    ("강하게 (-30 dB)", -30.0),
]
# 처리 품질: (화면 이름, 설정 값, whisper 모델)
# R6: '빠름'(small)을 없애고 large-v3-turbo 하나만 씁니다(묶음 크기 축소). 언어 판별은 small.
TRANSCRIBE_MODEL = "turbo"
# 예상 처리 시간(녹음 길이 대비). 측정 근거: docs/라운드/R4/changes.md. 사용자 PC 는 더 느릴 수 있습니다.
SPEED_NOTE = "처리 시간: 녹음 길이의 약 {m}배(4코어 기준 측정. 코어가 많으면 더 빠름)"
SILENT_WARN_S = 60  # 이 시간 동안 소리가 전혀 없으면 안내
AUTO_DEVICE = "자동(윈도우에서 쓰는 장치 그대로)"
SPEED_FACTOR = "0.4"  # 4코어 컨테이너 측정(R4·R6). 코어가 많으면 더 빠를 수 있음
LOG_TAIL_LINES = 30


def _exc_text(e: BaseException, lines: int = 10) -> str:
    import traceback

    tb = "".join(traceback.format_exception(type(e), e, e.__traceback__)).rstrip().splitlines()
    return f"{type(e).__name__}: {e}\n" + "\n".join(tb[-lines:])


def error_report(where: str, err_text: str, devices: dict | None = None) -> str:
    """[오류 내용 복사] 에 담는 글: 버전·윈도우 버전·PC 사양·장치·오류·최근 기술 로그(회의 내용 없음)."""
    from . import __version__

    si = sysinfo.system_summary()
    lines = [f"회의 녹음·기록 {__version__}", f"윈도우/OS: {platform.platform()}",
             f"파이썬: {sys.version.split()[0]}, exe: {bool(getattr(sys, 'frozen', False))}",
             f"CPU 논리 코어: {si['cpu_logical']}, 계산 스레드: {si['threads']}, "
             f"총 메모리: {si['memory_total_mb']}MB, 세션: {si['session']}"]
    if devices:
        lines.append("마지막으로 연 장치: " + ", ".join(f"{('마이크' if k == 'mic' else '스피커')}={v}"
                                                   for k, v in devices.items()))
    lines += [f"문제: {where}", "", err_text.rstrip(), "", f"최근 로그(최대 {LOG_TAIL_LINES}줄):"]
    try:
        log_file = sysinfo.log_dir() / "app.log"
        tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL_LINES:]
        lines += tail or ["(로그 없음)"]
    except OSError:
        lines.append("(로그 없음)")
    # 사용자 폴더 경로(C:\\Users\\<이름>)는 가립니다(감사 E1).
    return sysinfo.mask_user_paths("\n".join(lines))


def fmt_elapsed(s: float) -> str:
    s = int(s)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def open_folder(p: Path) -> None:
    try:
        if os.name == "nt":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as e:
        messagebox.showerror("폴더 열기", f"폴더를 열 수 없습니다.\n{p}\n{e}")


class App:
    def __init__(self, root: tk.Tk, minimized: bool = False):
        self.root = root
        self.settings = paths.load_settings()
        self.out_dir = Path(self.settings.get("output_dir") or paths.default_output_dir())
        self.q: queue.Queue = queue.Queue()
        self.recorder: Recorder | None = None
        self.backend = None
        self.backend_error = None
        self.mics: list[DeviceInfo] = []
        self.spks: list[DeviceInfo] = []
        self.last_folder: Path | None = None
        self.processing = False
        self.bg_transcriber = None
        self._stopping_bg = None
        self._now = datetime.now
        self.schedule_rules: list[schedule.ScheduleRule] = schedule.load_rules(self.settings.get("schedules"))
        self._active_sched_key: str | None = None
        self._active_sched_end: datetime | None = None
        self._active_sched_label: str = ""
        self._active_sched_covered: set[str] = set()
        self._done_sched_keys: set[str] = set()
        self.cancel_flag = threading.Event()
        self.silent_since = {"mic": None, "loop": None}
        self.last_devices: dict = {}

        root.title("회의 녹음·기록")
        root.minsize(580, 0)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build()
        self._prune_expired_once_rules(save=True)
        self._refresh_schedule_ui()
        if os.name == "nt" and sysinfo.get_autostart():
            sysinfo.set_autostart(True)  # 프로그램 폴더 이동 시 경로 자동 최신화
        self._init_backend()
        self.root.after(200, self._tick)
        self._check_models()
        if minimized:
            self.root.after(100, self._minimize_window)

    def _minimize_window(self):
        try:
            self.root.iconify()
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 화면 구성
    def _build(self):
        pad = {"padx": 8, "pady": 2}
        f = ttk.LabelFrame(self.root, text="1. 장치")
        f.pack(fill="x", **pad)
        self.use_mic_var = tk.BooleanVar(value=bool(self.settings.get("use_mic", True)))
        self.use_mic_chk = ttk.Checkbutton(f, text="내 마이크 사용", variable=self.use_mic_var,
                                           command=self._on_use_mic_check)
        self.use_mic_chk.grid(row=0, column=0, sticky="w", padx=6, pady=2)
        self.mic_cb = ttk.Combobox(f, state="readonly", width=48, values=[AUTO_DEVICE])
        self.mic_cb.grid(row=0, column=1, sticky="we", padx=6)
        self.mic_cb.current(0)
        ttk.Label(f, text="상대방 소리(스피커)").grid(row=1, column=0, sticky="w", padx=6, pady=2)
        self.spk_cb = ttk.Combobox(f, state="readonly", width=48, values=[AUTO_DEVICE])
        self.spk_cb.grid(row=1, column=1, sticky="we", padx=6)
        self.spk_cb.current(0)
        ttk.Button(f, text="장치 새로고침", command=self.refresh_devices).grid(row=0, column=2, rowspan=2, padx=6)
        ttk.Label(f, text="보통은 '자동' 그대로 두십시오. 특정 장치로 고정하고 싶을 때만 고릅니다.",
                  foreground="#555").grid(row=2, column=0, columnspan=2, sticky="w", padx=6)
        self.check_btn = ttk.Button(f, text="장치 점검", command=self.check_devices)
        self.check_btn.grid(row=2, column=2, padx=6, pady=2)
        # 장치 계층·목록 문제를 숨기지 않고 보여 주는 칸(문제 있을 때만 보임)
        self.dev_err = tk.StringVar(value="")
        self.dev_err_label = tk.Label(f, textvariable=self.dev_err, fg="#b71c1c", wraplength=430,
                                      justify="left", anchor="w")
        self.copy_btn = ttk.Button(f, text="오류 내용 복사", command=self.copy_error)
        self._err_report = ""
        f.columnconfigure(1, weight=1)

        f = ttk.LabelFrame(self.root, text="2. 녹음")
        f.pack(fill="x", **pad)
        self.start_btn = ttk.Button(f, text="● 녹음 시작", command=self.start_recording)
        self.start_btn.grid(row=0, column=0, padx=6, pady=4)
        self.pause_btn = ttk.Button(f, text="❚❚ 일시정지", command=self.toggle_pause, state="disabled")
        self.pause_btn.grid(row=0, column=1, padx=6)
        self.stop_btn = ttk.Button(f, text="■ 중지", command=self.stop_recording, state="disabled")
        self.stop_btn.grid(row=0, column=2, padx=6)
        self.mic_toggle_btn = ttk.Button(f, text="마이크 끄기", command=self.toggle_mic)
        self.mic_toggle_btn.grid(row=0, column=3, padx=6)
        self.elapsed_var = tk.StringVar(value="00:00:00")
        ttk.Label(f, textvariable=self.elapsed_var, font=("Segoe UI", 16)).grid(row=0, column=4, padx=12)
        self.mic_label_var = tk.StringVar(value="나(마이크)")
        ttk.Label(f, textvariable=self.mic_label_var).grid(row=1, column=0, sticky="w", padx=6)
        self.mic_bar = ttk.Progressbar(f, maximum=100, length=300)
        self.mic_bar.grid(row=1, column=1, columnspan=4, sticky="we", padx=6, pady=1)
        ttk.Label(f, text="상대방(스피커)").grid(row=2, column=0, sticky="w", padx=6)
        self.loop_bar = ttk.Progressbar(f, maximum=100, length=300)
        self.loop_bar.grid(row=2, column=1, columnspan=4, sticky="we", padx=6, pady=1)
        # 주기적 요일·시간대 / 1회 녹음 예약
        sf = ttk.Frame(f)
        sf.grid(row=3, column=0, columnspan=5, sticky="we", padx=6, pady=(4, 1))
        def_s, def_e = schedule.default_schedule_inputs(self._now())
        ttk.Label(sf, text="녹음 예약").pack(side="left")
        ttk.Label(sf, text="시작").pack(side="left", padx=(8, 3))
        self.sched_start_var = tk.StringVar(value=def_s)
        self.sched_start_entry = ttk.Entry(sf, textvariable=self.sched_start_var, width=6)
        self.sched_start_entry.pack(side="left")
        ttk.Label(sf, text="~ 종료").pack(side="left", padx=(6, 3))
        self.sched_end_var = tk.StringVar(value=def_e)
        self.sched_end_entry = ttk.Entry(sf, textvariable=self.sched_end_var, width=6)
        self.sched_end_entry.pack(side="left")
        ttk.Label(sf, text="메모").pack(side="left", padx=(8, 3))
        self.sched_label_var = tk.StringVar(value="")
        self.sched_label_entry = ttk.Entry(sf, textvariable=self.sched_label_var, width=12)
        self.sched_label_entry.pack(side="left", fill="x", expand=True)
        self.sched_add_btn = ttk.Button(sf, text="예약 추가", command=self.add_schedule_rule)
        self.sched_add_btn.pack(side="left", padx=(6, 0))

        df = ttk.Frame(f)
        df.grid(row=4, column=0, columnspan=5, sticky="we", padx=6, pady=1)
        ttk.Label(df, text="반복 요일").pack(side="left", padx=(0, 6))
        self.sched_day_vars: list[tk.BooleanVar] = []
        for wd_txt in schedule.WEEKDAY_LABELS:
            v = tk.BooleanVar(value=False)
            self.sched_day_vars.append(v)
            ttk.Checkbutton(df, text=wd_txt, variable=v).pack(side="left", padx=2)
        ttk.Button(df, text="평일", width=4,
                   command=lambda: self._set_weekdays_preset((0, 1, 2, 3, 4))).pack(side="left", padx=(8, 2))
        ttk.Button(df, text="매일", width=4,
                   command=lambda: self._set_weekdays_preset((0, 1, 2, 3, 4, 5, 6))).pack(side="left", padx=2)
        ttk.Button(df, text="1회", width=4,
                   command=lambda: self._set_weekdays_preset(())).pack(side="left", padx=2)

        lf = ttk.Frame(f)
        lf.grid(row=5, column=0, columnspan=5, sticky="we", padx=6, pady=1)
        self.sched_list = tk.Listbox(lf, height=2, exportselection=False)
        self.sched_list.pack(side="left", fill="x", expand=True)
        self.sched_list.bind("<Double-Button-1>", lambda _e: self.toggle_selected_schedule())
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.sched_list.yview)
        sb.pack(side="left", fill="y")
        self.sched_list.configure(yscrollcommand=sb.set)
        bf = ttk.Frame(lf)
        bf.pack(side="left", padx=(6, 0))
        self.sched_toggle_btn = ttk.Button(bf, text="켜기/끄기", width=9, command=self.toggle_selected_schedule)
        self.sched_toggle_btn.pack(side="left", padx=(0, 3))
        self.sched_del_btn = ttk.Button(bf, text="삭제", width=5, command=self.delete_selected_schedule)
        self.sched_del_btn.pack(side="left")

        self._sched_hint = "요일 미선택=1회, 선택=매주 반복 (종료에 '60분' 입력 가능 · Win+L 잠금 대응)"
        self.sched_status_var = tk.StringVar(value=self._sched_hint)
        self.sched_status_label = ttk.Label(f, textvariable=self.sched_status_var, foreground="#555", wraplength=640)
        self.sched_status_label.grid(row=6, column=0, columnspan=5, sticky="w", padx=6)

        self.autostart_var = tk.BooleanVar(value=sysinfo.get_autostart())
        self.autostart_chk = ttk.Checkbutton(
            f, text="Windows 시작 시 최소화로 자동 실행 (예약 대기용 · 대기 시 메모리 소량)",
            variable=self.autostart_var, command=self.toggle_autostart)
        self.autostart_chk.grid(row=7, column=0, columnspan=5, sticky="w", padx=6)

        self.rec_warn = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.rec_warn, foreground="#b35c00", wraplength=640).grid(
            row=8, column=0, columnspan=5, sticky="w", padx=6)
        # 장치 끊김 등 지금 녹음에 문제가 있을 때 띄우는 빨간 경고
        self.rec_alarm = tk.StringVar(value="")
        self.alarm_label = tk.Label(f, textvariable=self.rec_alarm, fg="white", bg="#c62828",
                                    font=("Segoe UI", 11, "bold"), wraplength=640, justify="left")
        self._alarm_shown = False
        f.columnconfigure(4, weight=1)
        self._sync_mic_widgets()

        f = ttk.LabelFrame(self.root, text="3. 글로 옮기기")
        f.pack(fill="x", **pad)
        ttk.Label(f, text="회의 언어").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        self.lang_cb = ttk.Combobox(f, state="readonly", width=20, values=[n for n, _ in LANG_CHOICES])
        self.lang_cb.grid(row=0, column=1, sticky="w", padx=6)
        lang = self.settings.get("language")
        self.lang_cb.current(next((i for i, (_, v) in enumerate(LANG_CHOICES) if v == lang), 0))
        ttk.Label(f, text="마이크 소음 차단").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.mic_cut_cb = ttk.Combobox(f, state="readonly", width=20, values=[n for n, _ in MIC_CUT_CHOICES])
        self.mic_cut_cb.grid(row=1, column=1, sticky="w", padx=6)
        saved_cut = self.settings.get("mic_min_db", -40.0) if "mic_min_db" in self.settings else -40.0
        self.mic_cut_cb.current(next((i for i, (_, v) in enumerate(MIC_CUT_CHOICES) if v == saved_cut), 2))
        ttk.Label(f, text="이번 회의 용어").grid(row=2, column=0, sticky="w", padx=6, pady=3)
        self.meeting_terms_var = tk.StringVar(value="")
        self.meeting_terms_entry = ttk.Entry(f, textvariable=self.meeting_terms_var, width=42)
        self.meeting_terms_entry.grid(row=2, column=1, columnspan=2, sticky="we", padx=6, pady=3)
        ttk.Label(f, text="쉼표로 구분해 넣으면 이번 회의의 인식 힌트와 교정 용어 최상단에 우선 반영됩니다.",
                  foreground="#555").grid(row=3, column=0, columnspan=3, sticky="w", padx=6)
        ttk.Label(f, text="참석자(선택, 쉼표 구분)").grid(row=4, column=0, sticky="w", padx=6, pady=3)
        self.attendees_var = tk.StringVar(value="")
        self.attendees_entry = ttk.Entry(f, textvariable=self.attendees_var, width=42)
        self.attendees_entry.grid(row=4, column=1, columnspan=2, sticky="we", padx=6, pady=3)
        self.speed_var = tk.StringVar(value=SPEED_NOTE.format(m=SPEED_FACTOR))
        ttk.Label(f, textvariable=self.speed_var, foreground="#555").grid(
            row=5, column=0, columnspan=3, sticky="w", padx=6)
        self.glossary_var = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.glossary_var, foreground="#555", wraplength=420).grid(
            row=6, column=0, columnspan=2, sticky="w", padx=6)
        ttk.Button(f, text="용어 파일 열기", command=self.open_glossary).grid(row=6, column=2, padx=6, pady=2)
        self._update_glossary_note()
        self.auto_var = tk.BooleanVar(value=self.settings.get("auto_process", True))
        ttk.Checkbutton(f, text="녹음을 멈추면 바로 글로 옮기기", variable=self.auto_var).grid(
            row=7, column=0, columnspan=2, sticky="w", padx=6, pady=3)
        self.bg_transcribe_var = tk.BooleanVar(value=bool(self.settings.get("bg_transcribe", False)))
        ttk.Checkbutton(
            f, text="녹음 중 미리 글로 옮기기 (끝난 뒤 대기 단축, PC 부하·팬 소음 증가 가능)",
            variable=self.bg_transcribe_var).grid(row=8, column=0, columnspan=3, sticky="w", padx=6, pady=2)
        self.prog = ttk.Progressbar(f, maximum=100, length=300)
        self.prog.grid(row=9, column=0, columnspan=2, sticky="we", padx=6, pady=4)
        self.cancel_btn = ttk.Button(f, text="처리 취소", command=self.cancel_processing, state="disabled")
        self.cancel_btn.grid(row=9, column=2, padx=6)
        self.prog_var = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.prog_var).grid(row=10, column=0, columnspan=3, sticky="w", padx=6)
        f.columnconfigure(1, weight=1)

        f = ttk.LabelFrame(self.root, text="4. 결과")
        f.pack(fill="x", **pad)
        self.out_var = tk.StringVar(value=f"저장 폴더: {self.out_dir}")
        ttk.Label(f, textvariable=self.out_var, wraplength=420).grid(row=0, column=0, columnspan=2, sticky="w", padx=6)
        ttk.Button(f, text="저장 폴더 바꾸기", command=self.change_out_dir).grid(row=0, column=2, padx=6, pady=3)
        self.open_btn = ttk.Button(f, text="결과 폴더 열기", command=self.open_result, state="disabled")
        self.open_btn.grid(row=1, column=0, padx=6, pady=4, sticky="w")
        self.speaker_btn = ttk.Button(f, text="화자 이름 지정 / 음성 지문…", command=self.open_speaker_dialog)
        self.speaker_btn.grid(row=1, column=1, columnspan=2, padx=6, pady=4, sticky="w")
        self.reproc_btn = ttk.Button(f, text="회의 폴더 다시 처리…", command=self.reprocess_folder)
        self.reproc_btn.grid(row=2, column=0, padx=6, pady=4, sticky="w")
        self.file_btn = ttk.Button(f, text="음성 파일 하나 처리…", command=self.process_single_file)
        self.file_btn.grid(row=2, column=1, padx=6, sticky="w")

        self.status = tk.StringVar(value="준비되었습니다.")
        ttk.Label(self.root, textvariable=self.status, relief="sunken", anchor="w").pack(fill="x", side="bottom")

    # ------------------------------------------------------------ 장치
    def _init_backend(self) -> bool:
        """장치 계층을 엽니다. 실패하면 원인을 화면에 보여 주고 False."""
        try:
            self.backend = default_backend()
        except Exception as e:
            self.backend = None
            self.backend_error = e
            log.exception("장치 계층을 열 수 없음")
            self._show_device_error(
                "소리 장치 기능을 시작하지 못했습니다. [장치 새로고침]을 눌러 다시 시도해 보시고, "
                "계속되면 [오류 내용 복사]를 눌러 담당자에게 보내 주십시오.",
                "장치 계층 열기", _exc_text(e))
            self.start_btn.configure(state="disabled")
            self.status.set("소리 장치를 쓸 수 없습니다(녹음 불가). 기존 녹음 처리는 됩니다.")
            return False
        self.backend_error = None
        self._hide_device_error()
        self.start_btn.configure(state="normal")
        self._load_device_lists()
        return True

    def refresh_devices(self):
        """[장치 새로고침]: 장치 계층이 없으면 만들기부터 다시 시도합니다."""
        if self.recorder and self.recorder.running:
            return
        if self.backend is None:
            if self._init_backend():
                self.status.set("소리 장치 기능을 다시 시작했습니다.")
            return
        self._load_device_lists()

    def _load_device_lists(self):
        try:
            self.mics = self.backend.list_microphones()
            self.spks = self.backend.list_speakers()
        except Exception as e:
            self.mics, self.spks = [], []
            log.exception("장치 목록 오류")
            self._fill(self.mic_cb, [], None)
            self._fill(self.spk_cb, [], None)
            self._show_device_error(
                "장치 목록을 읽지 못했습니다. '자동'으로는 그대로 녹음할 수 있습니다.",
                "장치 목록 읽기", _exc_text(e))
            return
        self._hide_device_error()
        self._fill(self.mic_cb, self.mics, self.settings.get("mic_id"))
        self._fill(self.spk_cb, self.spks, self.settings.get("speaker_id"))
        if not self.mics or not self.spks:
            self.status.set("장치 목록이 비어 있습니다. '자동'으로 녹음을 시도할 수 있습니다.")

    @staticmethod
    def _fill(cb: ttk.Combobox, devs: list[DeviceInfo], saved: str | None):
        """맨 위는 '자동', 그 아래 장치 목록. 저장된 장치(id)가 목록에 있으면 그것을, 없으면 '자동'.

        예전 설정 호환: mic_id/speaker_id 가 없거나 None 이면 '자동'(예전에도 '기본 장치 따라가기').
        """
        names = [AUTO_DEVICE] + [("(현재 기본) " if d.is_default else "") + d.name for d in devs]
        cb.configure(values=names)
        idx = next((i + 1 for i, d in enumerate(devs) if saved and d.id == saved), 0)
        cb.current(idx)

    def _selected(self, cb: ttk.Combobox, devs: list[DeviceInfo]) -> str | None:
        """고른 장치 id. '자동'이면 None(녹음 스레드가 윈도우 기본 장치를 직접 열고, 바뀌면 따라감).
        목록의 장치를 고르면 그 장치로 고정합니다(현재 기본 장치를 골라도 고정, 감사 N3)."""
        i = cb.current()
        if i <= 0 or i - 1 >= len(devs):
            return None
        return devs[i - 1].id

    def check_devices(self):
        """[장치 점검]: 녹음하지 않고 고른 마이크·스피커를 1초씩 열어 소리 크기와 연 방법을 보여 줍니다."""
        if self.recorder and self.recorder.running:
            messagebox.showinfo("장치 점검", "녹음 중에는 점검할 수 없습니다. 녹음 막대를 보십시오.")
            return
        if self.backend is None and not self._init_backend():
            return
        use_mic = bool(self.use_mic_var.get())
        mic_id = self._selected(self.mic_cb, self.mics)
        spk_id = self._selected(self.spk_cb, self.spks)
        self.check_btn.configure(state="disabled")
        self.status.set("장치 점검 중… (2~3초, 말하거나 소리를 틀어 두면 크기가 보입니다)")
        backend = self.backend

        def work():
            res = ([check_device(backend, "mic", mic_id, 1.0)] if use_mic else []) + [
                check_device(backend, "loop", spk_id, 1.0)
            ]
            self.q.put(("check", res))

        threading.Thread(target=work, name="device-check", daemon=True).start()

    def _check_done(self, res: list[dict]):
        self.check_btn.configure(state="normal")
        parts = ([] if any(r["kind"] == "mic" for r in res) else ["내 마이크: 미사용 (꺼짐)"]) + [
            check_text(r) for r in res
        ]
        text = "\n\n".join(parts)
        log.info("장치 점검: %s", [{k: r.get(k) for k in ("kind", "ok", "device", "combo", "samplerate", "level_db")}
                                for r in res])
        if all(r["ok"] for r in res):
            self.status.set("장치 점검: 장치가 정상적으로 열렸습니다." if len(res) == 1 else "장치 점검: 두 장치 모두 열렸습니다.")
            self.last_devices = {("mic" if r["kind"] == "mic" else "loop"): r["device"] for r in res}
            messagebox.showinfo("장치 점검", text)
        else:
            self.status.set("장치 점검: 열지 못한 장치가 있습니다. [오류 내용 복사]로 내용을 보낼 수 있습니다.")
            self._show_device_error("장치 점검: 열지 못한 장치가 있습니다. '자동'으로 바꾸거나 다른 장치를 골라 보시고, "
                                    "계속되면 [오류 내용 복사]를 눌러 담당자에게 보내 주십시오.", "장치 점검", text)
            messagebox.showwarning("장치 점검", text[:1500])

    def _show_device_error(self, msg: str, where: str, err_text: str):
        self.dev_err.set(msg)
        self._err_report = error_report(where, err_text, self.last_devices)
        self.dev_err_label.grid(row=3, column=0, columnspan=2, sticky="we", padx=6, pady=(4, 2))
        self.copy_btn.grid(row=3, column=2, padx=6, pady=(4, 2))

    def _hide_device_error(self):
        self.dev_err.set("")
        self._err_report = ""
        self.dev_err_label.grid_remove()
        self.copy_btn.grid_remove()

    def copy_error(self):
        """오류 내용(기술 정보)을 클립보드에 넣습니다."""
        text = self._err_report or error_report("(표시된 오류 없음)", "", self.last_devices)
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set("오류 내용을 복사했습니다. 메일·메신저에 붙여 넣어 보내 주십시오.")

    def _check_models(self):
        missing = models.missing_models()
        if missing:
            if not models.missing_for(TRANSCRIBE_MODEL, auto_language=True):
                log.info("화자 분리 모델 없음(2트랙으로 동작): %s", missing)
            elif not models.missing_for(TRANSCRIBE_MODEL, auto_language=False):
                self.status.set("언어 판별 모델 파일이 없습니다. 회의 언어를 '영어' 나 '한국어' 로 정하면 처리할 수 있습니다.")
                log.error("모델 없음: %s", missing)
            else:
                self.status.set("모델 파일이 없습니다. 압축을 다시 풀어 주십시오(models 폴더 필요).")
                log.error("모델 없음: %s", missing)
        if not paths.path_is_safe_for_native(paths.models_dir()):
            messagebox.showwarning(
                "폴더 위치", "프로그램 폴더 경로에 한글이 있어 모델을 못 읽을 수 있습니다.\n"
                "압축을 C:\\MeetingRecorder 처럼 영어로만 된 폴더에 풀어 주십시오.")

    # ------------------------------------------------------------ 마이크 사용 전환
    def _sync_mic_widgets(self):
        enabled = bool(self.use_mic_var.get())
        recording = bool(self.recorder and self.recorder.running)
        self.mic_toggle_btn.configure(text="마이크 끄기" if enabled else "마이크 켜기")
        self.mic_label_var.set("나(마이크)" if enabled else "나(마이크 꺼짐)")
        if not recording:
            self.mic_cb.configure(state="readonly" if enabled else "disabled")
        if not enabled:
            self.mic_bar["value"] = 0

    def _recording_status_text(self) -> str:
        tags = []
        if self.bg_transcriber is not None:
            tags.append("미리 글로 옮기기 켜짐")
        if not self.use_mic_var.get():
            tags.append("마이크 꺼짐")
        suffix = f"({', '.join(tags)})" if tags else ""
        return f"녹음 중{suffix}… 저장 위치: {self.last_folder}"

    def _on_use_mic_check(self):
        self.set_mic_enabled(bool(self.use_mic_var.get()))

    def toggle_mic(self):
        self.set_mic_enabled(not self.use_mic_var.get())

    def set_mic_enabled(self, enabled: bool):
        enabled = bool(enabled)
        self.use_mic_var.set(enabled)
        self.settings["use_mic"] = enabled
        paths.save_settings(self.settings)
        self._sync_mic_widgets()
        rec = self.recorder
        if not (rec and rec.running):
            return
        if not enabled:
            rec.set_mic_enabled(False)
            self.silent_since["mic"] = None
            if not rec.paused:
                self.status.set(self._recording_status_text())
            log.info("녹음 중 마이크 끔")
            return
        if rec.has_mic_track():
            rec.set_mic_enabled(True)
            self.silent_since["mic"] = time.monotonic()
            if not rec.paused:
                self.status.set(self._recording_status_text())
            log.info("녹음 중 마이크 켬")
            return
        # 마이크 미사용으로 시작했다가 녹음 중간에 켜는 경우: 별도 스레드에서 장치를 엽니다.
        self.mic_toggle_btn.configure(state="disabled")
        self.use_mic_chk.configure(state="disabled")
        self.status.set("마이크를 켜는 중…")

        def work():
            try:
                rec.set_mic_enabled(True)
                self.q.put(("mic_open", True, None))
            except Exception as e:
                log.exception("녹음 중 마이크 열기 실패")
                self.q.put(("mic_open", False, e))

        threading.Thread(target=work, name="mic-open", daemon=True).start()

    def _mic_open_done(self, ok: bool, err: Exception | None):
        self.mic_toggle_btn.configure(state="normal")
        self.use_mic_chk.configure(state="normal")
        rec = self.recorder
        if ok and rec and rec.running:
            self.silent_since["mic"] = time.monotonic()
            self.last_devices = rec.device_names()
            self._sync_mic_widgets()
            if not rec.paused:
                self.status.set(self._recording_status_text())
            log.info("녹음 중 마이크 연결 완료: %s", self.last_devices.get("mic"))
            return
        self.use_mic_var.set(False)
        self.settings["use_mic"] = False
        paths.save_settings(self.settings)
        self._sync_mic_widgets()
        if rec and rec.running and not rec.paused:
            self.status.set(self._recording_status_text())
        if err is not None:
            messagebox.showwarning("마이크 켜기",
                                   f"마이크를 열지 못했습니다. 상대방 소리 녹음은 계속됩니다.\n\n{err}")

    # ------------------------------------------------------------ 녹음 예약
    def _has_enabled_schedule(self) -> bool:
        return self._active_sched_end is not None or any(r.enabled for r in self.schedule_rules)

    def _update_keep_awake(self):
        busy = bool((self.recorder and self.recorder.running) or self.processing or self._has_enabled_schedule())
        sysinfo.keep_awake(busy)

    def _set_weekdays_preset(self, days: tuple[int, ...]):
        day_set = set(days)
        for i, v in enumerate(self.sched_day_vars):
            v.set(i in day_set)

    def _save_schedule_rules(self):
        self.settings["schedules"] = schedule.dump_rules(self.schedule_rules)
        paths.save_settings(self.settings)

    def _prune_expired_once_rules(self, save: bool = True) -> bool:
        now = self._now()
        kept = [r for r in self.schedule_rules
                if not schedule.is_rule_expired_once(r, now, done_keys=self._done_sched_keys)]
        if len(kept) == len(self.schedule_rules):
            return False
        self.schedule_rules = kept
        if save:
            self._save_schedule_rules()
        return True

    def _selected_schedule_index(self) -> int | None:
        sel = self.sched_list.curselection()
        if sel:
            idx = int(sel[0])
            if 0 <= idx < len(self.schedule_rules):
                return idx
        if len(self.schedule_rules) == 1:
            return 0
        return None

    def _refresh_schedule_ui(self, select_idx: int | None = None):
        if select_idx is None:
            sel = self.sched_list.curselection()
            select_idx = int(sel[0]) if sel else None
        self.sched_list.delete(0, tk.END)
        for r in self.schedule_rules:
            self.sched_list.insert(tk.END, schedule.format_rule_line(r))
        if select_idx is not None and 0 <= select_idx < len(self.schedule_rules):
            self.sched_list.selection_set(select_idx)
        now = self._now()
        st = schedule.format_next_status(
            self.schedule_rules, now,
            active_end_at=self._active_sched_end,
            active_label=self._active_sched_label,
            done_keys=self._done_sched_keys,
            default_hint=self._sched_hint,
        )
        self.sched_status_var.set(st)
        has_active = self._active_sched_end is not None or (
            schedule.next_upcoming(self.schedule_rules, now, done_keys=self._done_sched_keys) is not None
        )
        self.sched_status_label.configure(foreground="#0d47a1" if has_active else "#555")
        self._update_keep_awake()

    def add_schedule_rule(self):
        now = self._now()
        days = [i for i, v in enumerate(self.sched_day_vars) if v.get()]
        try:
            rule = schedule.parse_rule(
                self.sched_start_var.get(),
                self.sched_end_var.get(),
                weekdays=days,
                now=now,
                label=self.sched_label_var.get(),
            )
        except ValueError as e:
            messagebox.showwarning("녹음 예약", str(e))
            return
        self.schedule_rules.append(rule)
        self._save_schedule_rules()
        self.sched_label_var.set("")
        self._refresh_schedule_ui(select_idx=len(self.schedule_rules) - 1)
        self.status.set(f"예약을 추가했습니다: {schedule.format_rule_line(rule)}")
        log.info("녹음 예약 추가: %s", rule.to_dict())

    def toggle_selected_schedule(self):
        idx = self._selected_schedule_index()
        if idx is None:
            return
        rule = self.schedule_rules[idx]
        rule.enabled = not rule.enabled
        self._save_schedule_rules()
        self._refresh_schedule_ui(select_idx=idx)
        self.status.set(f"예약을 {'켰습니다' if rule.enabled else '껐습니다'}: {schedule.format_rule_line(rule)}")
        log.info("녹음 예약 상태 변경: id=%s enabled=%s", rule.id, rule.enabled)

    def delete_selected_schedule(self):
        idx = self._selected_schedule_index()
        if idx is None:
            return
        rule = self.schedule_rules.pop(idx)
        if self._active_sched_key and self._active_sched_key.startswith(f"{rule.id}:"):
            self._active_sched_key = None
            self._active_sched_end = None
            self._active_sched_label = ""
            self._active_sched_covered.clear()
        self._save_schedule_rules()
        next_sel = min(idx, len(self.schedule_rules) - 1) if self.schedule_rules else None
        self._refresh_schedule_ui(select_idx=next_sel)
        self.status.set(f"예약을 삭제했습니다: {schedule.format_rule_line(rule)}")
        log.info("녹음 예약 삭제: id=%s", rule.id)

    def _finish_active_schedule(self):
        if self._active_sched_key:
            self._done_sched_keys.add(self._active_sched_key)
        self._done_sched_keys.update(self._active_sched_covered)
        self._active_sched_key = None
        self._active_sched_end = None
        self._active_sched_label = ""
        self._active_sched_covered.clear()
        self._prune_expired_once_rules(save=True)
        self._refresh_schedule_ui()

    def toggle_autostart(self):
        want = bool(self.autostart_var.get())
        ok, err = sysinfo.set_autostart(want)
        if not ok:
            self.autostart_var.set(not want)
            messagebox.showwarning("자동 실행", f"Windows 시작 시 자동 실행을 설정하지 못했습니다.\n\n{err}")
            return
        self.status.set(
            "Windows 시작 시 최소화로 자동 실행되도록 설정했습니다." if want
            else "Windows 시작 시 자동 실행을 해제했습니다."
        )
        log.info("Windows 시작 시 자동 실행: %s", want)

    def _check_schedule(self):
        now = self._now()
        if self._active_sched_end is not None:
            if not (self.recorder and self.recorder.running):
                self._finish_active_schedule()
                return
            # 겹치는 다른 활성 예약이 더 늦게 끝나면 종료 시각을 연장
            for r in self.schedule_rules:
                win = schedule.next_window(r, now, done_keys=self._done_sched_keys)
                if win is None:
                    continue
                s_at, e_at, occ_key = win
                if s_at <= now < e_at and occ_key != self._active_sched_key:
                    self._active_sched_covered.add(occ_key)
                    if e_at > self._active_sched_end:
                        self._active_sched_end = e_at
            if now >= self._active_sched_end:
                log.info("예약 종료 시각 도달: 자동 중지")
                self._finish_active_schedule()
                self.stop_recording()
                return
            self.sched_status_var.set(schedule.format_next_status(
                self.schedule_rules, now,
                active_end_at=self._active_sched_end,
                active_label=self._active_sched_label,
                done_keys=self._done_sched_keys,
                default_hint=self._sched_hint,
            ))
            return

        if self._prune_expired_once_rules(save=True):
            self._refresh_schedule_ui()
        nxt = schedule.next_upcoming(self.schedule_rules, now, done_keys=self._done_sched_keys)
        if nxt is None:
            return
        rule, start_at, end_at, occ_key = nxt
        if now >= start_at:
            if self.recorder and self.recorder.running:
                self._active_sched_key = occ_key
                self._active_sched_end = end_at
                self._active_sched_label = rule.label
                self._active_sched_covered = {occ_key}
            elif self.processing:
                self.sched_status_var.set("예약 시각 도달: 이전 처리 완료 후 바로 시작합니다…")
                return
            else:
                if self.start_recording(interactive=False):
                    self._active_sched_key = occ_key
                    self._active_sched_end = end_at
                    self._active_sched_label = rule.label
                    self._active_sched_covered = {occ_key}
                    log.info("예약 녹음 자동 시작(종료 예정 %s, 규칙 %s)",
                             end_at.isoformat(timespec="seconds"), rule.id)
                else:
                    self._done_sched_keys.add(occ_key)
                    self._prune_expired_once_rules(save=True)
                    self._refresh_schedule_ui()
                    self.status.set("예약 녹음을 시작하지 못했습니다. 장치 선택을 확인해 주십시오.")
                    return
        self.sched_status_var.set(schedule.format_next_status(
            self.schedule_rules, now,
            active_end_at=self._active_sched_end,
            active_label=self._active_sched_label,
            done_keys=self._done_sched_keys,
            default_hint=self._sched_hint,
        ))
        self.sched_status_label.configure(foreground="#0d47a1")

    # ------------------------------------------------------------ 녹음
    def start_recording(self, interactive: bool = True) -> bool:
        if self.processing:
            if interactive:
                messagebox.showinfo("녹음", "글로 옮기는 중입니다. 끝난 뒤(또는 취소 후) 녹음해 주십시오.")
            return False
        if self.backend is None and not self._init_backend():
            if interactive:
                messagebox.showerror("녹음 시작", "소리 장치 기능을 시작하지 못했습니다.\n"
                                     "창의 [오류 내용 복사]로 내용을 복사해 담당자에게 보내 주십시오.")
            return False
        use_mic = bool(self.use_mic_var.get())
        mic_id = self._selected(self.mic_cb, self.mics)
        spk_id = self._selected(self.spk_cb, self.spks)
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            free_gb = shutil.disk_usage(self.out_dir).free / 1e9
            if free_gb < 1.0:
                if interactive:
                    if not messagebox.askyesno(
                            "저장 공간", f"남은 공간이 {free_gb:.1f}GB 입니다(1시간에 약 0.25GB). 그래도 녹음할까요?"):
                        return False
                else:
                    log.warning("예약 녹음 시작 시 저장 공간 부족 경고: %.1fGB", free_gb)
            self.recorder = Recorder(self.backend)
            folder = self.recorder.start(self.out_dir, mic_id, spk_id, use_mic=use_mic)
        except Exception as e:
            log.exception("녹음 시작 실패")
            self.recorder = None
            self._show_device_error("녹음을 시작하지 못했습니다. 장치 선택을 '자동'으로 바꾸거나 [장치 새로고침] 후 "
                                    "다시 시도해 주십시오.", "녹음 시작", _exc_text(e))
            if interactive:
                messagebox.showerror("녹음 시작", f"녹음을 시작하지 못했습니다.\n장치 선택을 확인해 주십시오.\n\n{e}")
            return False
        self.settings.update({"mic_id": mic_id, "speaker_id": spk_id, "use_mic": use_mic,
                              "bg_transcribe": bool(self.bg_transcribe_var.get())})  # None = 자동
        paths.save_settings(self.settings)
        if self.backend_error is None:
            self._hide_device_error()
        self._update_keep_awake()
        self.last_folder = folder
        self.silent_since = {"mic": time.monotonic() if use_mic else None, "loop": time.monotonic()}
        self.start_btn.configure(state="disabled")
        self.pause_btn.configure(text="❚❚ 일시정지", state="normal")
        self.stop_btn.configure(state="normal")
        for w in (self.mic_cb, self.spk_cb, self.reproc_btn, self.file_btn):
            w.configure(state="disabled")
        self._sync_mic_widgets()
        sr = {k: t.sr for k, t in self.recorder.tracks.items()}
        self.last_devices = self.recorder.device_names()
        log.info("녹음 시작: 마이크사용=%s, 표본 주파수 %s, 장치 %s, 연 방법 %s, %s", use_mic, sr, self.last_devices,
                 self.recorder.device_combos(), sysinfo.system_summary())
        self.bg_transcriber = None
        if self.bg_transcribe_var.get() and not models.missing_for(TRANSCRIBE_MODEL, self._lang() is None):
            from .bg_transcribe import BackgroundTranscriber

            rec_ref = self.recorder
            self.bg_transcriber = BackgroundTranscriber(
                folder, language=self._lang(), model=TRANSCRIBE_MODEL,
                extra_terms=self._meeting_terms(), mic_min_db=self._mic_min_db(),
                guard=bool(self.settings.get("tail_text_guard", True)),
                paused=lambda: bool(rec_ref and rec_ref.paused))
            self.bg_transcriber.start()
        self.status.set(self._recording_status_text())
        return True

    def toggle_pause(self):
        if not self.recorder or not self.recorder.running:
            return
        if self.recorder.paused:
            self.recorder.resume()
            self.pause_btn.configure(text="❚❚ 일시정지")
            now = time.monotonic()
            self.silent_since = {"mic": now if self.recorder.mic_enabled else None, "loop": now}
            self.status.set(self._recording_status_text())
        else:
            self.recorder.pause()
            self.pause_btn.configure(text="▶ 재개")
            self.mic_bar["value"] = self.loop_bar["value"] = 0
            self.rec_warn.set("")
            self.status.set("일시정지됨 (재개를 누르면 이어서 녹음합니다)")

    def stop_recording(self):
        if not self.recorder or not self.recorder.running:
            return
        if self._active_sched_end is not None:
            self._finish_active_schedule()
        self.pause_btn.configure(text="❚❚ 일시정지", state="disabled")
        self.stop_btn.configure(state="disabled")
        bg = self.bg_transcriber
        self.bg_transcriber = None
        if bg is not None:
            try:
                bg.request_stop()  # UI 를 멈추지 않고 중단 신호만 먼저 보냄
            except Exception:
                log.exception("미리 처리 중지 요청 오류")
            self._stopping_bg = bg
        try:
            res = self.recorder.stop()
        except Exception as e:
            log.exception("녹음 중지 오류")
            messagebox.showerror("녹음 중지", f"녹음을 멈추는 중 오류가 났습니다.\n{e}")
            res = None
        self._update_keep_awake()
        self.start_btn.configure(state="normal")
        self.spk_cb.configure(state="readonly")
        self.mic_toggle_btn.configure(state="normal")
        self.use_mic_chk.configure(state="normal")
        self._sync_mic_widgets()
        for w in (self.reproc_btn, self.file_btn, self.open_btn):
            w.configure(state="normal")
        self.mic_bar["value"] = self.loop_bar["value"] = 0
        self.rec_warn.set("")
        self._show_alarm({})
        if res is None:
            return
        errs = {k: v["error"] for k, v in res.stats.items() if v.get("error")}
        mic_st = res.stats.get("mic")
        loop_st = res.stats.get("loop")
        mic_pad = (mic_st["frames_padded"] / max(1, mic_st["samplerate"])) if mic_st else 0.0
        loop_pad = (loop_st["frames_padded"] / max(1, loop_st["samplerate"])) if loop_st else 0.0
        log.info("녹음 끝: %.0f초, 채운 무음(초) mic=%.1f loop=%.1f, 오류=%s", res.seconds,
                 mic_pad, loop_pad, list(errs))
        msg = f"녹음이 끝났습니다({fmt_elapsed(res.seconds)})."
        if errs:
            msg += " 녹음 중 장치 문제가 있었습니다: " + ", ".join("마이크" if k == "mic" else "스피커" for k in errs)
            reconn = sum(v.get("reconnects", 0) for v in res.stats.values())
            if reconn:
                msg += f" (다시 연결 {reconn}번, 끊긴 동안은 무음)"
        self.status.set(msg)
        if self.auto_var.get():
            job = pipeline.job_for_folder(res.folder, self._lang())
            self._start_job(job, bg_waiter=bg)

    def _tick(self):
        self._check_schedule()
        rec = self.recorder
        if rec and rec.running:
            self.elapsed_var.set(fmt_elapsed(rec.elapsed()))
            if rec.paused:
                self.mic_bar["value"] = self.loop_bar["value"] = 0
                self.rec_warn.set("")
            else:
                lv = rec.levels()
                now = time.monotonic()
                warns = []
                for key, bar, label in (("mic", self.mic_bar, "내 마이크"), ("loop", self.loop_bar, "상대방 소리")):
                    if key == "mic" and not (rec.mic_enabled and rec.has_mic_track()):
                        bar["value"] = 0
                        continue
                    db = lv.get(key, -90.0)
                    bar["value"] = max(0.0, min(100.0, (db + 60.0) / 60.0 * 100.0))
                    if db > -55.0:
                        self.silent_since[key] = now
                    elif self.silent_since[key] and now - self.silent_since[key] > SILENT_WARN_S:
                        warns.append(f"{label}가 1분 넘게 조용합니다. 장치 선택을 확인해 주십시오.")
                        if key == "loop":
                            warns.append("원격(가상) PC 에서는 회의 소리가 이 PC 를 거치지 않고 사용 중인 단말에서 바로 "
                                         "나올 수 있어, 이 프로그램이 상대방 소리를 녹음하지 못할 수 있습니다.")
                if any(w.startswith("내 마이크") for w in warns):
                    warns.append("윈도우 설정 → 개인 정보 및 보안 → 마이크에서 '데스크톱 앱이 마이크에 "
                                 "액세스하도록 허용' 이 켜져 있는지도 확인해 주십시오.")
                self.rec_warn.set(" ".join(warns))
            self._show_alarm(rec.problems())
        self._drain_queue()
        self.root.after(200, self._tick)

    def _show_alarm(self, problems: dict):
        """장치 끊김 등은 창 안의 빨간 띠 + 제목 표시 + 알림음 1번으로 분명히 알립니다."""
        if problems:
            self.rec_alarm.set("⚠ " + " ".join(problems.values()))
            if not self._alarm_shown:
                self.alarm_label.grid(row=9, column=0, columnspan=5, sticky="we", padx=6, pady=4)
                self.root.title("⚠ 녹음 장치 문제 - 회의 녹음·기록")
                try:
                    self.root.bell()
                except tk.TclError:
                    pass
                self._alarm_shown = True
                log.warning("녹음 장치 문제: %s", list(problems))
        elif self._alarm_shown:
            self.alarm_label.grid_remove()
            self.rec_alarm.set("")
            self.root.title("회의 녹음·기록")
            self._alarm_shown = False

    # ------------------------------------------------------------ 처리
    def _lang(self):
        return LANG_CHOICES[max(0, self.lang_cb.current())][1]

    def _mic_min_db(self) -> float | None:
        return MIC_CUT_CHOICES[max(0, self.mic_cut_cb.current())][1]

    def _meeting_terms(self) -> list[str]:
        from . import glossary

        return glossary.parse_terms(self.meeting_terms_var.get())

    def _attendees(self) -> list[str]:
        raw = self.attendees_var.get()
        seen: set[str] = set()
        out: list[str] = []
        for part in raw.replace(";", ",").split(","):
            name = part.strip()
            if name and name not in seen:
                seen.add(name)
                out.append(name)
        return out

    def _update_glossary_note(self):
        try:
            from . import glossary

            self.glossary_var.set("용어: " + glossary.status_text())
        except Exception as e:
            log.warning("용어 파일 확인 실패: %s", type(e).__name__)
            self.glossary_var.set("용어: 확인하지 못함(용어 없이 처리)")

    def open_glossary(self):
        from . import glossary

        d = glossary.glossary_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        open_folder(d)

    def _start_job(self, job: pipeline.Job, bg_waiter=None):
        model = TRANSCRIBE_MODEL
        miss = models.missing_for(model, self._lang() is None)
        if miss:
            log.error("모델 없음(%s): %s", model, miss)
            hint = ("회의 언어를 '영어' 나 '한국어' 로 정하거나, " if not models.missing_for(model, False) else "")
            messagebox.showerror("모델 없음", "필요한 모델 파일이 없어 글로 옮길 수 없습니다.\n"
                                 f"{hint}압축을 다시 풀어 주십시오.")
            return
        job.model = model
        job.mark_low_conf = bool(self.settings.get("mark_low_conf", pipeline.MARK_LOW_CONF_DEFAULT))
        job.guard = bool(self.settings.get("tail_text_guard", True))  # 설정 파일에서 false 로 끌 수 있음
        job.recheck_unsure = bool(self.settings.get("recheck_unsure", False))  # 기본 끔(R6 되돌림)
        job.extra_terms = self._meeting_terms()
        job.attendees = self._attendees()
        job.mic_min_db = self._mic_min_db()
        self._update_glossary_note()  # 사용자가 용어 파일을 고쳤을 수 있음
        self.settings.update({"language": self._lang(), "auto_process": bool(self.auto_var.get()),
                              "mic_min_db": job.mic_min_db, "bg_transcribe": bool(self.bg_transcribe_var.get())})
        paths.save_settings(self.settings)
        log.info("처리 시작: 모델 %s", model)
        self.processing = True
        self.cancel_flag.clear()
        self.last_folder = job.folder
        self.cancel_btn.configure(state="normal")
        for w in (self.reproc_btn, self.file_btn, self.start_btn, self.speaker_btn):
            w.configure(state="disabled")
        self.prog["value"] = 0
        self.prog_var.set("시작하는 중…")
        sysinfo.keep_awake(True)
        prev_bg = self._stopping_bg
        self._stopping_bg = None
        t0 = time.monotonic()

        def progress(name, frac):
            self.q.put(("progress", name, frac, time.monotonic() - t0))

        def work():
            try:
                # 백그라운드 미리 전사 스레드가 완전히 종료·메모리 해제된 뒤에 본 처리를 시작합니다
                # (두 스레드가 동시에 whisper 모델을 올려 mkl_malloc 메모리 부족이 나는 현상 방지).
                wait_bg = bg_waiter or prev_bg
                if wait_bg is not None:
                    if wait_bg.is_alive():
                        progress("미리 처리 정리 중", 0.0)
                    pre = wait_bg.wait_and_collect(cancel=self.cancel_flag.is_set)
                    if bg_waiter is not None and pre is not None:
                        job.pre_transcribed = pre
                res = pipeline.run(job, progress, cancel=self.cancel_flag.is_set)
                self.q.put(("done", res, None))
            except InterruptedError:
                self.q.put(("done", None, "취소했습니다."))
            except MemoryError:
                log.exception("메모리 부족")
                self.q.put(("done", None,
                            "메모리가 부족합니다. 다른 프로그램을 닫고 [회의 폴더 다시 처리…]로 다시 시도해 주십시오"
                            "(녹음 파일은 저장되어 있습니다)."))
            except Exception as e:
                log.exception("처리 오류")
                msg_low = str(e).lower()
                if "malloc" in msg_low or "allocate memory" in msg_low or "out of memory" in msg_low:
                    self.q.put(("done", None,
                                "메모리가 부족합니다(할당 실패). 다른 프로그램을 닫고 [회의 폴더 다시 처리…]로 "
                                "다시 시도해 주십시오(녹음 파일은 저장되어 있습니다)."))
                else:
                    self.q.put(("done", None, f"처리 중 오류가 났습니다: {type(e).__name__}: {e}"))

        threading.Thread(target=work, name="process", daemon=True).start()

    def _drain_queue(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    _, name, frac, elapsed = msg
                    self.prog["value"] = frac * 100
                    eta = ""
                    if frac > 0.1:
                        remain = elapsed / frac * (1 - frac)
                        eta = f" · 남은 시간 약 {max(1, int(remain / 60 + 0.5))}분"
                    self.prog_var.set(f"{name} {frac * 100:.0f}%{eta}")
                elif msg[0] == "done":
                    self._job_done(msg[1], msg[2])
                elif msg[0] == "check":
                    self._check_done(msg[1])
                elif msg[0] == "mic_open":
                    self._mic_open_done(msg[1], msg[2])
        except queue.Empty:
            pass

    def _job_done(self, res, err):
        self.processing = False
        self._update_keep_awake()
        self.cancel_btn.configure(state="disabled")
        for w in (self.reproc_btn, self.file_btn, self.start_btn, self.open_btn, self.speaker_btn):
            w.configure(state="normal")
        if err:
            self.prog_var.set(err)
            self.status.set(err)
            if not err.startswith("취소"):
                messagebox.showerror("글로 옮기기", err)
            return
        self.prog["value"] = 100
        self.prog_var.set(pipeline.done_summary(res))
        self.status.set(f"결과: {self.last_folder}")

    def cancel_processing(self):
        if self.processing:
            self.cancel_flag.set()
            self.prog_var.set("취소하는 중… (지금 하던 부분이 끝나면 멈춥니다)")

    def reprocess_folder(self):
        d = filedialog.askdirectory(title="다시 처리할 회의 폴더를 고르십시오", initialdir=str(self.out_dir))
        if not d:
            return
        folder = Path(d)
        if not ((folder / MIC_FILE).is_file() or (folder / LOOP_FILE).is_file()):
            messagebox.showerror("다시 처리", f"이 폴더에 {MIC_FILE} 또는 {LOOP_FILE} 가 없습니다.")
            return
        self._start_job(pipeline.job_for_folder(folder, self._lang()))

    def process_single_file(self):
        f = filedialog.askopenfilename(
            title="처리할 음성 파일을 고르십시오",
            filetypes=[("음성 파일", "*.wav *.flac *.mp3 *.ogg"), ("모든 파일", "*.*")])
        if not f:
            return
        try:
            folder = new_meeting_folder(self.out_dir, datetime.now())
        except OSError as e:
            messagebox.showerror("음성 파일 처리", f"결과 폴더를 만들 수 없습니다.\n{e}")
            return
        job = pipeline.Job(folder, None, Path(f), self._lang(), enable_teams_log=False)
        self._start_job(job)

    # ------------------------------------------------------------ 결과
    def change_out_dir(self):
        d = filedialog.askdirectory(title="녹음·기록을 저장할 폴더", initialdir=str(self.out_dir))
        if d:
            self.out_dir = Path(d)
            self.out_var.set(f"저장 폴더: {self.out_dir}")
            self.settings["output_dir"] = str(self.out_dir)
            paths.save_settings(self.settings)

    def open_result(self):
        open_folder(self.last_folder or self.out_dir)

    def open_speaker_dialog(self):
        """화자 이름 지정(음성 지문 반영) 및 저장된 음성 지문 프로필 관리 창을 엽니다."""
        import tempfile

        from . import audio_io, merge, output, voiceprint

        win = tk.Toplevel(self.root)
        win.title("화자 이름 지정 / 음성 지문 관리")
        win.transient(self.root)
        win.minsize(640, 440)

        cur_folder = [self.last_folder if (self.last_folder and (self.last_folder / output.RESULT_JSON).is_file()) else None]
        preview_dir = [None]
        enrolling = [False]

        def _stop_preview_sound():
            if os.name != "nt":
                return
            try:
                import winsound

                winsound.PlaySound(None, 0)
            except Exception:
                pass

        def _on_dialog_close():
            _stop_preview_sound()
            if preview_dir[0] is not None:
                shutil.rmtree(preview_dir[0], ignore_errors=True)
                preview_dir[0] = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _on_dialog_close)

        top_f = ttk.LabelFrame(win, text="회의 폴더 화자 이름 지정")
        top_f.pack(fill="both", expand=True, padx=8, pady=6)

        hdr = ttk.Frame(top_f)
        hdr.pack(fill="x", padx=6, pady=4)
        folder_var = tk.StringVar(value=str(cur_folder[0]) if cur_folder[0] else "(처리된 회의 폴더를 고르십시오)")
        ttk.Label(hdr, textvariable=folder_var, wraplength=440).pack(side="left", fill="x", expand=True)

        list_wrap = ttk.Frame(top_f)
        list_wrap.pack(fill="both", expand=True, padx=6, pady=4)
        spk_canvas = tk.Canvas(list_wrap, highlightthickness=0, height=220)
        spk_sb = ttk.Scrollbar(list_wrap, orient="vertical", command=spk_canvas.yview)
        rows_frame = ttk.Frame(spk_canvas)
        rows_win_id = spk_canvas.create_window((0, 0), window=rows_frame, anchor="nw")
        spk_canvas.configure(yscrollcommand=spk_sb.set)
        spk_canvas.pack(side="left", fill="both", expand=True)
        spk_sb.pack(side="right", fill="y")

        def _on_rows_configure(_event=None):
            spk_canvas.configure(scrollregion=spk_canvas.bbox("all"))

        def _on_canvas_configure(event):
            spk_canvas.itemconfigure(rows_win_id, width=event.width)

        def _on_mousewheel(event):
            if getattr(event, "num", None) == 4:
                spk_canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                spk_canvas.yview_scroll(1, "units")
            elif getattr(event, "delta", 0):
                step = int(-event.delta / 120) or (-1 if event.delta > 0 else 1)
                spk_canvas.yview_scroll(step, "units")

        rows_frame.bind("<Configure>", _on_rows_configure)
        spk_canvas.bind("<Configure>", _on_canvas_configure)
        spk_canvas.bind("<Enter>", lambda _e: (
            spk_canvas.bind_all("<MouseWheel>", _on_mousewheel),
            spk_canvas.bind_all("<Button-4>", _on_mousewheel),
            spk_canvas.bind_all("<Button-5>", _on_mousewheel),
        ))
        spk_canvas.bind("<Leave>", lambda _e: (
            spk_canvas.unbind_all("<MouseWheel>"),
            spk_canvas.unbind_all("<Button-4>"),
            spk_canvas.unbind_all("<Button-5>"),
        ))

        entries: dict[str, tk.StringVar] = {}
        orig_names: dict[str, str] = {}

        vp_f = ttk.LabelFrame(win, text="저장된 음성 지문 프로필")
        vp_f.pack(fill="both", expand=False, padx=8, pady=6)
        vp_list = tk.Listbox(vp_f, height=5, exportselection=False)
        vp_list.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        vp_sb = ttk.Scrollbar(vp_f, orient="vertical", command=vp_list.yview)
        vp_sb.pack(side="left", fill="y", pady=6)
        vp_list.configure(yscrollcommand=vp_sb.set)
        vp_profiles: list[dict] = []

        def refresh_profiles():
            vp_profiles.clear()
            vp_list.delete(0, tk.END)
            store = voiceprint.VoiceprintStore()
            for prof in store.list_profiles():
                vp_profiles.append(prof)
                vp_list.insert(
                    tk.END,
                    f"{prof['name']} (샘플 {prof['sample_count']}개, {prof['total_sec']:.0f}초)",
                )

        def delete_selected_profile():
            sel = vp_list.curselection()
            if not sel:
                return
            idx = int(sel[0])
            if 0 <= idx < len(vp_profiles):
                name = vp_profiles[idx]["name"]
                store = voiceprint.VoiceprintStore()
                if store.delete_profile(name):
                    store.save()
                    refresh_profiles()
                    self.status.set(f"음성 지문 프로필을 삭제했습니다: {name}")

        ttk.Button(vp_f, text="선택 삭제", command=delete_selected_profile).pack(side="left", padx=6, pady=6, anchor="n")

        def _find_loop_audio(folder: Path) -> Path | None:
            loop_wav = folder / LOOP_FILE
            if loop_wav.is_file():
                return loop_wav
            return next(
                (
                    p for p in sorted(folder.iterdir())
                    if p.is_file() and p.suffix.lower() in (".wav", ".flac", ".ogg", ".mp3") and p.name != MIC_FILE
                ),
                None,
            )

        def _pick_sample_utterance(utts: list, spk_key: str):
            spk_utts = [u for u in utts if u.speaker == spk_key]
            if not spk_utts:
                return None, ""
            other_loop = [u for u in utts if u.speaker != spk_key and u.speaker != merge.ME]
            clean = [
                u for u in spk_utts
                if not any(min(u.end, o.end) > max(u.start, o.start) for o in other_loop)
            ]
            pool = clean or spk_utts
            best_seg = max(pool, key=lambda u: (float(u.end) - float(u.start), len((u.text or "").strip())))
            text_src = max(spk_utts, key=lambda u: len((u.text or "").strip()))
            preview = " ".join((text_src.text or "").split())
            if len(preview) > 42:
                preview = preview[:41] + "…"
            return best_seg, (preview or "(발언 텍스트 없음)")

        def _play_speaker_sample(folder: Path, spk_key: str, seg):
            src_wav = _find_loop_audio(folder)
            if src_wav is None or seg is None:
                messagebox.showinfo("3초 듣기", "재생할 수 있는 상대방 음성 파일이 없습니다.", parent=win)
                return
            try:
                import winsound
            except ImportError:
                messagebox.showinfo("3초 듣기", "3초 미리 듣기는 Windows에서만 지원됩니다.", parent=win)
                return
            try:
                if preview_dir[0] is None:
                    preview_dir[0] = Path(tempfile.mkdtemp(prefix="mrec_preview_"))
                safe_key = "".join(c if c.isalnum() or c in "-_" else "_" for c in spk_key)
                out_wav = preview_dir[0] / f"{safe_key}.wav"
                start_s = float(seg.start)
                end_s = min(float(seg.end), start_s + 3.0)
                if end_s <= start_s:
                    end_s = start_s + 0.5
                audio_io.slice_to_16k_mono(src_wav, out_wav, start_s, end_s)
                winsound.PlaySound(None, 0)
                winsound.PlaySound(str(out_wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
                self.status.set(f"{output.display_name(spk_key)} 샘플 재생 중 ({start_s:.1f}~{end_s:.1f}초)…")
            except Exception as e:
                messagebox.showwarning("3초 듣기", f"미리 듣기 재생에 실패했습니다.\n{e}", parent=win)

        def render_speakers():
            for child in rows_frame.winfo_children():
                child.destroy()
            entries.clear()
            orig_names.clear()
            folder = cur_folder[0]
            if not folder or not (folder / output.RESULT_JSON).is_file():
                ttk.Label(rows_frame, text="처리결과.json 이 있는 회의 폴더를 선택하면 화자 목록이 표시됩니다.",
                          foreground="#555").pack(anchor="w")
                return
            try:
                utts, _, names = output.load_result_json(folder)
            except Exception as e:
                ttk.Label(rows_frame, text=f"처리결과.json 읽기 실패: {e}", foreground="#b71c1c").pack(anchor="w")
                return
            spks = merge.speakers_in(utts)
            if not spks:
                ttk.Label(rows_frame, text="지정할 상대방 화자가 없습니다.", foreground="#555").pack(anchor="w")
                return
            has_audio = _find_loop_audio(folder) is not None
            for r_idx, spk_key in enumerate(spks):
                seg, preview = _pick_sample_utterance(utts, spk_key)
                ttk.Label(rows_frame, text=output.display_name(spk_key), width=12).grid(
                    row=r_idx, column=0, sticky="w", padx=4, pady=3)
                init_val = names.get(spk_key, "")
                orig_names[spk_key] = init_val
                var = tk.StringVar(value=init_val)
                entries[spk_key] = var
                ttk.Entry(rows_frame, textvariable=var, width=18).grid(
                    row=r_idx, column=1, sticky="w", padx=4, pady=3)
                play_btn = ttk.Button(
                    rows_frame,
                    text="▶ 3초 듣기",
                    width=10,
                    command=lambda f=folder, k=spk_key, s=seg: _play_speaker_sample(f, k, s),
                )
                if not has_audio or seg is None:
                    play_btn.configure(state="disabled")
                play_btn.grid(row=r_idx, column=2, sticky="w", padx=4, pady=3)
                ttk.Label(rows_frame, text=preview, foreground="#555", anchor="w").grid(
                    row=r_idx, column=3, sticky="we", padx=4, pady=3)
            rows_frame.columnconfigure(3, weight=1)
            spk_canvas.yview_moveto(0.0)

        def pick_folder():
            d = filedialog.askdirectory(title="화자 이름을 지정할 회의 폴더", initialdir=str(self.out_dir), parent=win)
            if not d:
                return
            f_path = Path(d)
            if not (f_path / output.RESULT_JSON).is_file():
                messagebox.showwarning("화자 이름 지정", f"선택한 폴더에 {output.RESULT_JSON} 파일이 없습니다.", parent=win)
                return
            cur_folder[0] = f_path
            folder_var.set(str(f_path))
            render_speakers()

        def _on_apply_done(updated: int, enrolled_total: int, err: Exception | None):
            enrolling[0] = False
            win_alive = False
            try:
                win_alive = bool(win.winfo_exists())
            except tk.TclError:
                win_alive = False
            if win_alive:
                apply_btn.configure(state="normal")
            if err is not None:
                self.status.set(f"화자 이름 지정 오류: {err}")
                if win_alive:
                    messagebox.showerror("화자 이름 지정", f"적용 중 오류가 났습니다.\n{err}", parent=win)
                return
            if win_alive:
                render_speakers()
                refresh_profiles()
            msg = f"화자 {updated}명의 이름을 결과 파일에 반영했습니다"
            if enrolled_total > 0:
                msg += f" (음성 지문 샘플 {enrolled_total}개 학습)"
            self.status.set(msg + ".")
            if win_alive:
                messagebox.showinfo("화자 이름 지정", msg + ".", parent=win)

        def apply_all():
            if enrolling[0]:
                return
            folder = cur_folder[0]
            if not folder or not entries:
                return
            changed_named: dict[str, str] = {}
            cleared_map: dict[str, str] = {}
            for spk_key, var in entries.items():
                val = var.get().strip()
                prev = orig_names.get(spk_key, "").strip()
                if val:
                    if val != prev:
                        changed_named[spk_key] = val
                elif prev:
                    cleared_map[spk_key] = ""
            if not changed_named and not cleared_map:
                messagebox.showinfo("화자 이름 지정", "변경된 화자 이름이 없습니다.", parent=win)
                return

            enrolling[0] = True
            apply_btn.configure(state="disabled")
            self.status.set("화자 이름 반영 및 음성 지문 학습 중…")

            def work():
                try:
                    if cleared_map:
                        output.apply_names(folder, cleared_map)
                    res_map = pipeline.enroll_speakers_from_result(folder, changed_named) if changed_named else {}
                    enrolled_total = sum(int(r.get("accepted", 0)) for r in res_map.values())
                    updated = len(changed_named) + len(cleared_map)
                    self.root.after(0, lambda: _on_apply_done(updated, enrolled_total, None))
                except Exception as e:
                    log.exception("화자 이름 지정/음성 지문 반영 오류")
                    self.root.after(0, lambda err=e: _on_apply_done(0, 0, err))

            threading.Thread(target=work, name="speaker-enroll", daemon=True).start()

        ttk.Button(hdr, text="폴더 고르기…", command=pick_folder).pack(side="right")
        apply_btn = ttk.Button(top_f, text="적용 및 음성 지문 반영", command=apply_all)
        apply_btn.pack(anchor="e", padx=6, pady=(0, 6))

        render_speakers()
        refresh_profiles()

    def on_close(self):
        if self.recorder and self.recorder.running:
            if not messagebox.askyesno("끝내기", "녹음 중입니다. 녹음을 멈추고 끝낼까요?\n(그때까지 녹음은 저장됩니다)"):
                return
            if self.bg_transcriber is not None:
                try:
                    self.bg_transcriber.stop(timeout=2.0)
                except Exception:
                    pass
                self.bg_transcriber = None
            try:
                self.recorder.stop()
            except Exception:
                log.exception("끝낼 때 녹음 중지 오류")
        elif self._has_enabled_schedule():
            n = sum(1 for r in self.schedule_rules if r.enabled)
            if not messagebox.askyesno(
                "끝내기",
                f"활성화된 녹음 예약이 {n}건 있습니다.\n"
                "프로그램을 끝내면 예약 녹음이 실행되지 않습니다(창을 최소화해 두면 예약이 유지됩니다).\n"
                "그래도 끝낼까요?",
            ):
                return
        if self.processing:
            if not messagebox.askyesno("끝내기", "글로 옮기는 중입니다. 취소하고 끝낼까요?\n(녹음 파일은 남고, 나중에 '회의 폴더 다시 처리'로 할 수 있습니다)"):
                return
            self.cancel_flag.set()
        sysinfo.keep_awake(False)
        self.root.destroy()


def main(minimized: bool = False) -> int:
    sysinfo.setup_logging()
    log.info("시작: 버전 %s (최소화=%s)", __import__("mrec").__version__, minimized)
    if os.name == "nt":
        try:  # 고해상도 화면에서 글자가 흐리지 않게
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root, minimized=minimized)
    root.mainloop()
    return 0

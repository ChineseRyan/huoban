"""Background job records, scheduling and worker wrapping."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from gui.review import REVIEW_PAGE
from huoban.writes import TargetLock, WriteConflict


@dataclass
class Session:
    """一次导入的会话状态。

    为什么不把事情全塞进 payload：G4 复核要拿同一个 `CleanResult` 带 adjust 重跑，
    G2 打包要用同一个 `Book`。重建这两样都得再读一遍原文、再洗一遍，
    那是几十秒的事，用户会以为卡死了。
    """

    source: Path
    result: object = None  # CleanResult
    # **产物目录**：成品 EPUB/AZW3 落这里（`<书名>_gui`，或用户在 ④ 页填的目录）。
    # 「只留成书」勾上（默认）时这个目录里**只剩成品**，中间态全在 `work`（见下）；
    # 没勾时中间态会从 work **复制**一份过来（`_publish_intermediates`），
    # 那份是给用户看的复制品。
    outdir: Path | None = None
    # **中间态目录**：`%LOCALAPPDATA%\huoban\work\<书标识>\`（见 gui/workdir.py）。
    # book.json / report.json / 封面封底 png / images\ 都在这里，用户看不见。
    # 为什么要跟 outdir 分开：单文件输出要求产物目录只留成品，而这三样东西
    # 还要用来判断归属、重跑复用、复查报告（todo/0.4.0.md 第 5 条约束）。
    work: Path | None = None
    adjust: dict | None = None
    extra: dict = field(default_factory=dict)
    # 这一趟会话处在哪个阶段：`idle` / `importing` / `building`。
    # `build_epub` 在锁内检查并原子切到 `building`：同一 Session 的第二次 build
    # 直接拒绝，不再起第二个 worker 写同一路径（R4-01）。
    state: str = "idle"
    # 当前 worker 的 token；收摊只允许清掉自己这一趟，避免旧 worker 把新任务置 idle。
    active_job: str = ""
    # 这个 Session 在 `_sessions` 里登记过的全部 job id（同一个 Session 会被
    # 重跑清洗登记到新 id 下，旧 id 为撤销保留）。终态「不要了」要按这份名单
    # 一次释放干净，否则旧 id 一直抓着整本正文与复核缓存（R4-03）。
    aliases: set[str] = field(default_factory=set)


@dataclass
class Job:
    """一个后台任务。`payload` 只有 done 之后才有值，且只算一次。

    `stage` 记这个 job 在走哪一段（"import" / "build"），
    只为了一件事：出错时知道该说"清洗失败"还是"打包失败"。
    光看异常类型判不出来 —— 打包时 `book.json` 被占用抛的是 `PermissionError`。
    """

    job_id: str
    done: bool = False
    error: str = ""
    # 同一件事的两种说法：error 是给用户看的人话，error_detail 是给开发者看的
    # 类名 + 原文。界面把后者收进「技术细节」，默认不展开 —— 一整屏 traceback
    # 糊到用户脸上，除了让人以为程序坏了没有任何用处。
    error_detail: str = ""
    error_title: str = ""
    payload: dict | None = None
    thread: threading.Thread | None = None
    # 从同步预检一直持有到 worker 提交完成的目标锁；worker 结束时释放。
    write_lock: TargetLock | None = None
    stage: str = "import"
    # 用户点了取消。线程本身掐不断（Python 没有可靠的跨平台做法），所以立旗子，
    # 由 worker 在三个地方各自看一眼：**清洗中途的检查点**（每 CANCEL_CHECK_LINES 行，
    # TODO/0.3.0.md 的「清洗中途检查点」）、写盘之前、写盘之后。
    # 写盘前看到 = 一个字节都不写；写盘后才看到 = 把刚产出的东西收进回收站。
    cancel_requested: bool = False
    cancelled: bool = False
    # 取消现在能真的早点生效：`clean_file` 有了检查点，worker 每 CANCEL_CHECK_LINES
    # 行查一次旗子（见 _run_import 里的 _step）。这里只记「停在哪」，给技术细节
    # 与日志用 —— **不上界面**（决定 7：界面不显示进度）。
    last_step: str = ""
    # 这次失败是"默认拒收、但用户可以硬来"的那一类（目前只有整本糊行）。
    # 界面看到它就把错误页的「仍然继续」亮出来，点了走 force_import 重跑。
    can_continue: bool = False


class InputError(Exception):
    """"这个文件根本不能处理"，与"处理到一半失败"分开。

    为什么要分：标题不一样。拖进一个 .epub 说"清洗失败"是误导 —— 清洗压根
    没开始。界面按 `error_title` 决定写"这个文件不能处理"还是"清洗失败"。
    """


class Cancelled(Exception):
    """用户点了取消。**不是错误**，不往界面上报，只用来把控制流拉出 worker。"""


class OneLineBook(InputError):
    """整本书糊在一两个超长行里：原文压根没有换行，段落是硬折出来的。

    为什么拒：本项目铁律是"不给没有换行的文本猜分段/断句"。硬猜出来的段落
    每一段都可能断在句子中间，用户拿到一本通篇错断的书，比拿到一屏说明更糟。

    为什么仍然抛 InputError 的子类：清洗确实没失败，失败的是"这本书的原文形态"，
    与文件不存在/0 字节是同一类。但 error_title 要单独说，见 _spawn。
    继承而不是并列，是为了 _friendly_error 那一条 str(exc) 直接复用。
    """


_PLAIN_TRAP = {
    "PermissionError": "文件被别的程序占着，或者没有写入权限。"
                       "关掉正在读它的软件（阅读器、网盘同步、杀毒扫描），再试一次。",
    "FileNotFoundError": "找不到这个文件了 —— 它可能被挪走或改名了。重新拖一次。",
    "IsADirectoryError": "这个位置是个目录，不是文件。",
    "NotADirectoryError": "路径中间有一段不是目录，检查一下输出目录。",
    "OSError": "读写文件的时候出错了：磁盘满了、路径太长，或者那个位置不能写。",
    "UnicodeDecodeError": "这个文件的编码认不出来，解不出正文。",
    "UnicodeEncodeError": "写文件的时候有些字符存不进去。",
    "BadZipFile": "这个 EPUB 的包结构坏了，打不开。",
    "zlib.error": "这个 EPUB 里有损坏的压缩内容，解不开。",
    "ValueError": "这本书的结构在清洗过程中变得不自洽了（多半是切章切出了问题）。",
    "KeyError": "处理过程中读到了缺失的字段 —— 这多半是程序的问题，不是书的问题。",
}


def _technical(exc: BaseException) -> str:
    """给开发者看的那一行：类名 + 原文。只进「技术细节」，默认不展开。"""
    msg = str(exc)
    name = type(exc).__name__
    return f"{name}: {msg}" if msg else name


def new_job(api, stage: str = "import") -> Job:
    job = Job(job_id=uuid.uuid4().hex[:12], stage=stage)
    with api._lock:
        api._jobs[job.job_id] = job
    return job


def session_worker(api, session: Session, fn, job_id: str = ""):
    """Reset session stage after success, cancellation, error or early return."""
    def run() -> None:
        try:
            fn()
        finally:
            with api._lock:
                if not job_id or session.active_job == job_id:
                    session.state = "idle"
                    session.active_job = ""

    return run


def spawn(api, job: Job, fn) -> None:
    """起 worker。异常一律落进 job.error，**不向前端抛**："""
    def run() -> None:
        try:
            fn()
        except Cancelled:
            # 取消不是失败：界面早就退回上一屏了，这里只负责别留下东西。
            job.cancelled = True
            job.payload = None
        except BaseException as exc:  # noqa: BLE001 - 线程里必须兜住一切
            job.error = api._friendly_error(exc)
            job.error_detail = _technical(exc)
            # 三种标题分开：文件不合格 / 打包失败 / 清洗失败。
            # 打 EPUB 时出问题说"清洗失败"是错的 —— 清洗早就成功了。
            #
            # **打包失败不能只看异常类型**：写盘时被占用的 `book.json` 抛的是
            # `PermissionError`（OSError 子类），地址写错抛 `OSError`，
            # 两者都不是 ValueError —— 只按类型分会落进"清洗失败"，
            # 用户看到"清洗失败"会去换文件试，而真正要处理的是占用/权限。
            if isinstance(exc, OneLineBook):
                # 这一类"默认拒收"必须留口子：判据不可能全对，误判一次就把
                # 用户挡在门外很难受。界面据此在错误页亮出「仍然继续」。
                job.error_title = "这个文件不能处理"
                job.can_continue = True
            elif isinstance(exc, (InputError, WriteConflict)):
                job.error_title = "这个文件不能处理"
            elif isinstance(exc, ValueError) or job.stage == "build":
                job.error_title = "打包失败"
            else:
                job.error_title = "清洗失败"
            job.payload = None
            # 栈不打到 stderr（库代码不 print；打包无控制台时 stderr 可能是 None）。
            # 开发者要的信息在 error_detail（类名 + 原文）里，界面收进「技术细节」。
        finally:
            job.done = True
            lock = job.write_lock
            job.write_lock = None
            if lock is not None:
                lock.release()

    t = threading.Thread(target=run, name=f"job-{job.job_id}", daemon=True)
    job.thread = t
    t.start()


class Api:
    """`webview.create_window(..., js_api=Api())` 挂上去的那个对象。

    方法签名里别用 Path / dataclass：返回值会被 `json.dumps` 序列化后塞进 JS，
    带不了 Python 对象。全部用手写 dict。
    """

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        # 插入序 dict 当有序集合用：超上限按序淘汰最旧项，不再用 set.pop() 随机踢。
        self._authorized_inputs: dict[str, None] = {}
        self._authorized_products: set[str] = set()
        self._authorized_product_dirs: set[str] = set()
        self._window = None

    def _authorize_input(self, path: Path | str) -> None:
        """原生侧授权一个用户明确选入/拖入的输入路径。"""
        api_mod = __import__('gui.api', fromlist=['*'])
        try:
            key = api_mod.os.path.normcase(str(Path(path).absolute()))
        except (OSError, ValueError):
            return
        with self._lock:
            self._authorized_inputs.pop(key, None)
            self._authorized_inputs[key] = None
            while len(self._authorized_inputs) > 32:
                self._authorized_inputs.pop(next(iter(self._authorized_inputs)))

    def _input_authorized(self, path: Path | str) -> bool:
        api_mod = __import__('gui.api', fromlist=['*'])
        try:
            key = api_mod.os.path.normcase(str(Path(path).absolute()))
        except (OSError, ValueError):
            return False
        with self._lock:
            return key in self._authorized_inputs

    @staticmethod
    def _path_key(path: Path | str) -> str:
        api_mod = __import__('gui.api', fromlist=['*'])
        return api_mod.os.path.normcase(str(Path(path).absolute()))

    def _authorize_product(self, path: Path | str, outdir: Path | str) -> None:
        with self._lock:
            self._authorized_products.add(self._path_key(path))
            self._authorized_product_dirs.add(self._path_key(outdir))

    def _revoke_product(self, path: Path | str) -> None:
        with self._lock:
            self._authorized_products.discard(self._path_key(path))

    def _product_allowed(self, path: Path | str) -> bool:
        with self._lock:
            return self._path_key(path) in self._authorized_products

    def _product_dir_allowed(self, path: Path | str) -> bool:
        with self._lock:
            return self._path_key(path) in self._authorized_product_dirs

    def _new_job(self, stage: str='import') -> Job:
        return new_job(self, stage)

    def _session_worker(self, session: Session, fn, job_id: str=''):
        return session_worker(self, session, fn, job_id)

    def _spawn(self, job: Job, fn) -> None:
        return spawn(self, job, fn)

    @staticmethod
    def _is_one_line_book(book, report: dict) -> bool:
        """整本糊成一两个超长行、且一章都没切出来 —— 这类书默认拒收。

        判据刻意只有两条，且都来自报告里的证据、不做任何猜测：
          1. 一章都没切出来。切出了章节说明结构还在，超长行只是局部问题，
             不该拦人（正常书正文里引用几个章节号很常见，实测基线 book05
             就出现过 suspected 为真而全书正常）。
          2. oneline.suspected 为真 —— 它在 diagnose.whole_book_in_one_line
             里只认「存在超过 3000 字的行」这一条，不再看"一行里塞了几个章节号"
             （旧判据在 78 字的注释清单上误报过一次）。

        与 tools/batch_check.py 的 flags_of 同一口径（那边写作"0 章 + 超长行"）。
        """
        if list(getattr(book, 'chapters', []) or []):
            return False
        oneline = (report or {}).get('oneline') or {}
        return bool(oneline.get('suspected'))

    @staticmethod
    def _friendly_error(exc: BaseException) -> str:
        """把异常翻成一句用户能懂的话。

        ★ 不许把类名与异常原文直接拼给用户：早先就是 f"{type(exc).__name__}: {exc}"，
          一个失败的 clean 会让 720×520 的整屏变成一行没有等宽字体的 traceback。
          用户不需要知道它叫 ValueError，他需要知道"现在能不能重试"。
          技术细节走 _technical()，界面收在「技术细节」折叠里。
        """
        if isinstance(exc, SystemExit):
            return str(exc.code or exc) or '处理失败'
        if isinstance(exc, MemoryError):
            return '内存不够了：这本书太大，请改用命令行 `python -m huoban clean` 处理'
        if isinstance(exc, InputError):
            return str(exc)
        if isinstance(exc, WriteConflict):
            return str(exc)
        plain = _PLAIN_TRAP.get(type(exc).__name__)
        if plain:
            return plain
        return '处理这本书的时候出了个意料之外的问题。换个文件再试一次；如果每次都这样，把「技术细节」里的内容发给我。'

    def _run_import(self, job: Job, session: Session) -> None:
        """G1 的唯一一条流水线：解析路径 → 清洗 → 落产物 → 出摘要。

        apply_adjust 的待生效 adjust 由 `session.extra['_adjust_jobs'][job_id]` 传入，
        这里取出即删；只有全部成功才在锁内与 `result` 一起提交 `session.adjust`，
        失败/取消都保持旧状态。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        src = session.source
        if not src.exists():
            raise InputError(f'文件不存在：{src}')
        if not src.is_file():
            raise InputError(f'这不是一个文件：{src}')
        suffix = src.suffix.lower()
        if suffix not in api_mod.INPUT_SUFFIXES:
            if suffix in api_mod.DOC_SUFFIXES:
                raise InputError(f'虽为书稿，活板无能为力：活板只收 TXT 与 EPUB。这个是 {src.suffix}，先另存为 TXT 再拖进来。')
            raise InputError(f'只接受 TXT 或 EPUB 文件，这个是 {src.suffix or "无后缀"}')
        size = src.stat().st_size
        if size > api_mod.MAX_INPUT_BYTES:
            raise InputError(f'文件 {size / 1024 / 1024:.1f} MB，超过 {api_mod.MAX_INPUT_BYTES // 1024 // 1024} MB 上限')
        if size == 0:
            raise InputError('这个文件是空的（0 字节），里面没有正文')
        if suffix in api_mod.EPUB_SUFFIXES:
            self._run_import_epub(job, session)
            return

        def _step(done: int, total: int, stage: str) -> None:
            """清洗中途的检查点：每 CANCEL_CHECK_LINES 步查一次取消旗子。

            回调里只做取模、读一个布尔、写一个短字符串 —— 条目明写「回调里别做重活」。
            `Cancelled` 从这里抛出去，一路冒过 `clean_file`，落到 `_spawn` 的
            `except Cancelled` 分支，所以用户看到的是「取消了」，不是「清洗失败」。
            """
            if done % api_mod.CANCEL_CHECK_LINES and done != total:
                return
            job.last_step = f'{stage} {done}/{total}'
            if job.cancel_requested:
                raise Cancelled
        pending_adjust = session.extra.get('_adjust_jobs') or {}
        has_override = job.job_id in pending_adjust
        run_adjust = pending_adjust.pop(job.job_id, None) if has_override else session.adjust
        result = api_mod.clean_file(src, adjust=run_adjust, on_step=_step)
        if job.cancel_requested:
            raise Cancelled
        book, report = (result.book, result.report)
        if not session.extra.get('force_one_line') and self._is_one_line_book(book, report):
            raise OneLineBook('整本书几乎都糊在一两个超长行里 —— 原文很可能压根没有换行，段落是网页排版时硬折出来的。\n\n这种情况不做自动分段：在没有换行的文本上猜句子边界，等于替你改写正文，猜错了没法还原。\n\n建议回原文把换行修好（一般重新下载一次 TXT 就能拿到带段落断行的版本），再拖进来。\n\n如果你确认这本书就是要这么读，点下面「仍然继续」，照旧清洗、成书（成书后是一整段没有分段的文字）。')
        outdir = api_mod._default_outdir(src, book.title or src.stem)
        outdir_was_new = not outdir.exists()
        api_mod.ensure_safe_directory(outdir)
        work = api_mod.workdir_mod.ensure(src)
        names = ('book.json', 'report.json', 'adjust.json')
        preexisting = {name: (work / name).exists() for name in names}
        images_existed = (work / api_mod.IMAGES_DIR).exists()
        hit = api_mod.conflicts((work / 'book.json', work / 'report.json', work / 'adjust.json'), src)
        if hit:
            raise SystemExit(f'输出路径与输入文件相同，拒绝写入：{hit[0]}')
        api_mod.save_book(book, work / 'book.json', protect=(src,))
        api_mod.atomic_write_text(work / 'report.json', api_mod._dumps(report), inputs=(src,))
        if run_adjust:
            api_mod.atomic_write_text(work / 'adjust.json', api_mod._dumps(run_adjust), inputs=(src,))
        api_mod.workdir_mod.write_claim(src, outdir)
        payload = api_mod._summary(report, outdir=outdir, report_dir=work)
        payload['meta'] = api_mod._book_meta(book)
        payload['glyphs'] = api_mod._book_glyphs(book)
        if job.cancel_requested:
            # 只回收本次新建的中间文件，重洗前就在的旧文件不能跟着被收走。
            for name in names:
                target = work / name
                if not preexisting[name] and target.is_file():
                    api_mod._recycle(target)
            if not images_existed and (work / api_mod.IMAGES_DIR).is_dir():
                api_mod._recycle(work / api_mod.IMAGES_DIR)
            if outdir_was_new and outdir.is_dir() and (not any(outdir.iterdir())):
                api_mod._recycle(outdir)
            raise Cancelled
        with self._lock:
            session.result = result
            session.outdir = outdir
            session.work = work
            if has_override:
                session.adjust = run_adjust
            job.payload = payload

    def _build_plan(self, session: Session, meta: dict) -> dict:
        """算出「这次付梓落在哪、撞没撞车」—— 不写任何产物，最多把输出目录建出来。

        **这份判断只有这一处**：`build_epub` 拿它做**同步预检**（撞了同名文件时
        界面必须还留在 ④ 页弹窗，不许先闪一下处理页），`_run_build` 拿它干正事。
        两边各写一遍，迟早会漂。

        会碰磁盘的只有「④ 页/偏好给的输出目录不存在就建」—— 与 0.4.0 之前一致，
        且发生在任何成品、任何中间态之前。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        meta = meta or {}
        book = session.result.book
        title = str(meta.get('title') or '').strip()
        stem = api_mod.safe_name(title or book.title or session.source.stem, fallback='未命名')
        work = session.work or session.outdir
        effective = api_mod.prefs_mod.resolve({'format': meta.get('format'), 'outdir': meta.get('outdir'), 'single_file': meta.get('single_file'), 'delete_source': meta.get('delete_source')}, api_mod.prefs_mod.load())
        out_dir = session.outdir
        raw_out = str(effective['outdir'] or '').strip()
        if raw_out:
            try:
                cand = Path(raw_out).expanduser()
                api_mod.ensure_safe_directory(cand)
                if cand.is_dir():
                    out_dir = cand
            except OSError:
                out_dir = session.outdir
        want_epub, want_azw3 = api_mod._plan_outputs(effective['format'], meta.get('azw3'))
        epub_path = out_dir / f'{stem}.epub'
        azw3_path = out_dir / f'{stem}.azw3'
        targets = ([epub_path] if want_epub else []) + ([azw3_path] if want_azw3 else [])
        hits = [t for t in targets if t.exists()]
        source_conflict = any((self._same_file(t, session.source) for t in hits))
        conflict = None
        if hits:
            first = hits[0]
            conflict = {'kind': api_mod.CONFLICT_SOURCE if self._same_file(first, session.source) else api_mod.CONFLICT_PRODUCT, 'name': first.name, 'path': str(first)}
        return {'title': title, 'stem': stem, 'work': work, 'effective': effective, 'out_dir': out_dir, 'want_epub': want_epub, 'want_azw3': want_azw3, 'epub_path': epub_path, 'azw3_path': azw3_path, 'targets': targets, 'conflict': conflict, 'source_conflict': source_conflict}

    def _run_build(self, job: Job, session: Session, meta: dict) -> None:
        """G2 流水线：拿会话里的 Book → 生成 EPUB → 落盘 → 出完成页数据。

        全程不重新清洗：`session.result.book` 就是 G1 那份，重洗一遍要几十秒，
        而且如果原文在这期间被改了，用户拿到的会是一份他从没看过报告的包。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        if session.result is None or session.outdir is None:
            raise InputError('这次会话的清洗结果不在了，请重新拖一次文件')
        book = session.result.book
        source_identity = api_mod._file_identity(session.source)
        meta = meta or {}
        title = str(meta.get('title') or '').strip()
        author = api_mod._meta_author(meta, book)
        language = str(meta.get('language') or '').strip() or 'zh-CN'
        if title:
            book.title = title
        book.author = author
        book.encoding = book.encoding or (session.result.report.get('encoding') or {}).get('chosen', '')
        problems = api_mod.validate_items(book)
        plan = self._build_plan(session, meta)
        work = plan['work']
        effective = plan['effective']
        out_dir = plan['out_dir']
        want_epub, want_azw3 = (plan['want_epub'], plan['want_azw3'])
        epub_path, azw3_path = (plan['epub_path'], plan['azw3_path'])
        source_conflict = plan['source_conflict']
        confirmed = bool(meta.get('confirm_overwrite'))
        delete_source_applied = bool(effective['delete_source'])
        overwrite_allowed = self._overwrite_allowed(plan, confirmed)
        if api_mod.same_file(work / 'book.json', session.source):
            raise WriteConflict(f"书信息要回写到 {work / 'book.json'}，但那个文件就是原稿本身（{session.source.name} 的硬链接）：拒绝覆盖输入。请删掉那个硬链接再付梓。")
        if plan['conflict'] and (not overwrite_allowed):
            job.payload = {'needs_confirm': True, 'conflict': plan['conflict']}
            return
        modified = api_mod._modified_from(session.source)
        cover_path = self._cover_for_build(session, meta)
        back_path = self._back_for_build(session, meta)
        protected: list[Path] = [session.source]
        if cover_path:
            protected.append(cover_path)
        if back_path:
            protected.append(back_path)
        image_dir = session.extra.get('images_dir')
        if image_dir:
            for paras in (book.front_matter, *(c.paragraphs for c in book.chapters), book.tail_matter):
                for para in paras:
                    if para.kind != 'image':
                        continue
                    safe = api_mod.safe_image_name(para.text)
                    if safe:
                        protected.append(Path(image_dir).joinpath(*safe.split('/')))
        build_to = epub_path if want_epub else work / api_mod.AZW3_STEP_EPUB
        from huoban.epub import write_epub

        fonts_on = bool(effective['fonts'])
        font_selection: dict[str, str] = {}
        font_plugin_warnings: list[str] = []
        if fonts_on:
            try:
                from huoban.plugins.fonts import resolve_selection

                font_selection, font_plugin_warnings = resolve_selection()
            except Exception as exc:  # noqa: BLE001 - 插件坏了不能挡成书
                font_plugin_warnings = [f'字体插件配置读取失败（{exc}）：所有角色退回系统字体回退链']

        def _write_epub(to: Path):
            result = write_epub(
                book, to,
                title=title or None, author=author or None, language=language,
                cover_path=cover_path, back_cover=back_path, modified=modified,
                fonts=fonts_on, font_selection=font_selection if fonts_on else None,
                image_dir=session.extra.get('images_dir'),
            )
            for warning in font_plugin_warnings:
                if warning not in result.warnings:
                    result.warnings.append(warning)
            return result
        epub_existed = build_to.exists()
        epub_part = api_mod._part_path(build_to)
        try:
            result = _write_epub(epub_part)
        except BaseException:
            if epub_part.exists():
                api_mod._recycle(epub_part)
            raise
        if job.cancel_requested:
            api_mod._recycle(epub_part)
            api_mod._clean_build_work(work)
            raise Cancelled
        commit_inputs = protected
        if want_epub and build_to.exists():
            source_alias = api_mod.same_file(build_to, session.source)
            actual_kind = api_mod.CONFLICT_SOURCE if source_alias else api_mod.CONFLICT_PRODUCT
            allowed = confirmed or (actual_kind == api_mod.CONFLICT_SOURCE and delete_source_applied)
            if not allowed:
                api_mod._recycle(epub_part)
                job.payload = {'needs_confirm': True, 'conflict': {'kind': actual_kind, 'name': build_to.name, 'path': str(build_to)}}
                return
            if source_alias and allowed:
                commit_inputs = [p for p in protected if not api_mod.same_file(p, session.source)]
        try:
            api_mod._commit_part(epub_part, build_to, inputs=commit_inputs)
        except BaseException:
            if epub_part.exists():
                api_mod._recycle(epub_part)
            raise
        meta_problem = ''
        try:
            api_mod.save_book(book, work / 'book.json', protect=(session.source,))
        except OSError as exc:
            meta_problem = f'书信息没写回 book.json（{exc.__class__.__name__}）：成品不受影响，但下次用 --book-json 打包会用到旧的书名/作者'
        publish_problem = ''
        if bool(effective['single_file']):
            if out_dir.name.endswith(api_mod.OUTDIR_SUFFIX):
                for name in api_mod.INTERMEDIATE_NAMES:
                    legacy = out_dir / name
                    if legacy.exists() and (not self._same_file(legacy, session.source)):
                        api_mod._recycle(legacy)
        else:
            publish_problem = api_mod._publish_intermediates(work, out_dir, session.source)
        azw3_info: dict | None = None
        azw3_part: Path | None = None

        def _rollback_outputs() -> None:
            """取消 = 这次没发生：撤掉本次新写、且没顶掉旧文件的产物。

            覆盖确认那一支已经用新文件替掉了旧文件（旧的进了回收站），再撤
            新文件会让用户新旧都没有，所以那一支不撤 —— 宁可留一本新书，
            也不能让他两本都没有。
            """
            if not epub_existed and want_epub and epub_path.exists():
                api_mod._recycle(epub_path)
            if azw3_part is None and want_azw3 and azw3_path.exists():
                api_mod._recycle(azw3_path)
            if not want_epub and build_to.exists():
                api_mod._recycle(build_to)
        if want_azw3:
            if confirmed and azw3_path.exists():
                azw3_part = api_mod._part_path(azw3_path)
            azw3_inputs = protected
            if api_mod.same_file(azw3_part or azw3_path, session.source) and overwrite_allowed:
                azw3_inputs = [p for p in protected if not api_mod.same_file(p, session.source)]
            api_mod.ensure_safe_target(azw3_part or azw3_path, azw3_inputs)
            azw3_info = self._export_azw3(build_to, azw3_part or azw3_path)
            if job.cancel_requested:
                if azw3_part is not None and azw3_part.exists():
                    api_mod._recycle(azw3_part)
                _rollback_outputs()
                api_mod._clean_build_work(work)
                raise Cancelled
            if azw3_info.get('error'):
                if azw3_part is not None and azw3_part.exists():
                    api_mod._recycle(azw3_part)
                if not want_epub:
                    api_mod._recycle(build_to)
                    raise SystemExit(f"AZW3 没能生成：{azw3_info['error']}。这次偏好设的是只出 AZW3，所以没有 EPUB 可以留。")
            elif azw3_part is not None:
                try:
                    api_mod._commit_part(azw3_part, azw3_path, inputs=azw3_inputs)
                except BaseException:
                    if azw3_part.exists():
                        api_mod._recycle(azw3_part)
                    raise
        product = azw3_path if not want_epub else epub_path
        job.payload = api_mod._epub_summary(result, product, book, problems, cover_path=cover_path, meta_problem=meta_problem, report_dir=work)
        if azw3_info is not None:
            job.payload['azw3'] = azw3_info
            if azw3_info.get('error'):
                job.payload['alerts'].append({'level': 'layout', 'text': f"AZW3 没能生成：{azw3_info['error']}（EPUB 不受影响）"})
        self._authorize_product(product, out_dir)
        if azw3_info and (not azw3_info.get('error')) and azw3_info.get('path'):
            self._authorize_product(azw3_info['path'], out_dir)
        job.payload['product'] = str(product)
        job.payload['format'] = effective['format']
        if publish_problem:
            job.payload['alerts'].append({'level': 'layout', 'text': publish_problem})
        if not want_epub:
            api_mod._recycle(build_to)
        if job.cancel_requested:
            _rollback_outputs()
            api_mod._clean_build_work(work)
            raise Cancelled
        wanted = bool(effective['delete_source'])
        blocked = ''
        if wanted and meta_problem:
            blocked = '书信息没能写回，原稿没有动。'
        elif wanted and azw3_info and azw3_info.get('error'):
            blocked = 'AZW3 没转成，原稿没有动。'
        source_deleted = False
        if source_conflict and (confirmed or delete_source_applied):
            source_deleted = api_mod._file_identity(session.source) != source_identity
            if wanted and (not source_deleted):
                if blocked:
                    job.payload['alerts'].append({'level': 'layout', 'text': blocked})
                else:
                    status = api_mod._recycle_status(session.source)
                    source_deleted = status == api_mod.RECYCLED
                    api_mod._report_source_recycle(status, job.payload)
        elif wanted and (not blocked):
            status = api_mod._recycle_status(session.source)
            source_deleted = status == api_mod.RECYCLED
            api_mod._report_source_recycle(status, job.payload)
        elif wanted and blocked:
            job.payload['alerts'].append({'level': 'layout', 'text': blocked})
        job.payload['source_deleted'] = source_deleted

    @staticmethod
    def _overwrite_allowed(plan: dict, confirmed: bool) -> bool:
        """这次覆盖是否**已有授权**（有授权就不弹窗）。

        撞旧产物（product）：只认用户在弹窗里按住确认过（`confirm_overwrite`）。
        撞用户原稿（source）：偏好里勾了「删去原稿」也算授权 —— 勾它就是
        「原稿可以进回收站」的明确表态，等于已经回答过那个弹窗
        （docs/notes/reject-write-dialog.md 的「弹窗条件是『删去原稿』没勾」）。
        没有冲突当然不用问。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        conflict = plan.get('conflict')
        if not conflict:
            return True
        if confirmed:
            return True
        return conflict.get('kind') == api_mod.CONFLICT_SOURCE and bool(plan['effective']['delete_source'])

    @staticmethod
    def _same_file(a: Path, b: Path) -> bool:
        """两个路径是不是同一个文件（实现只有模块级 `_samefile` 那一份）。"""
        api_mod = __import__('gui.api', fromlist=['*'])
        return api_mod._samefile(a, b)

    def _export_protected_inputs(self) -> list[Path]:
        """所有会话原稿 + 原生授权输入：export_kf8 一个都不许覆盖（含硬链接别名）。"""
        with self._lock:
            inputs = [s.source for s in self._sessions.values() if s is not None and s.source]
            inputs.extend(Path(key) for key in self._authorized_inputs)
        seen: set[str] = set()
        unique: list[Path] = []
        for p in inputs:
            key = self._path_key(p)
            if key not in seen:
                seen.add(key)
                unique.append(Path(p))
        return unique

    def export_kf8(self, epub_path: str, out_path: str='', *, file_version: int=8) -> dict:
        """用**自研实现**（`huoban/kf8.py`）把 EPUB 转成 AZW3，不依赖 Calibre。

        2026-11-28 起**这就是默认路径**：界面上那个 AZW3 勾走 `_export_azw3`，
        它内部调用同一套 `huoban/kf8.py`。这个方法保留给开发者手动调。

        参数：
          epub_path    要转换的 EPUB（只读打开，绝不修改）
          out_path     输出路径（必须 `.azw3` 结尾）；不给就在 EPUB 旁边同名 `.azw3`
          file_version 8 = KF8（默认）；6 = MOBI7。
                       **实测差异**（本机 Calibre 当校验器）：
                       MOBI7 与 KF8 都能被完整读回（正文、目录；KF8 连内嵌字体
                       也能原样还原）。字体在真机上是否生效还没验，所以默认
                       路径暂不切过来。

        返回 `{"ok": True, "path", "size_bytes", "seconds", ...}` 或
        `{"error": 一句人话}`。**绝不抛异常给界面**（js_api 契约）。
        """
        from huoban import kf8 as kf8_mod
        api_mod = __import__('gui.api', fromlist=['*'])
        src = Path(epub_path).expanduser()
        dst = Path(out_path).expanduser() if out_path else src.with_suffix('.azw3')
        if dst.suffix.lower() != '.azw3':
            return {'error': 'AZW3 输出文件名必须以 .azw3 结尾'}
        protected = self._export_protected_inputs()
        if api_mod.conflicts((dst,), src, *protected):
            return {'error': f'输出目标与原稿或输入文件是同一个文件，拒绝覆盖：{dst}'}
        if dst.exists() and not self._product_allowed(dst):
            return {'error': f'目标位置已有一个不是本次产物的文件，为避免覆盖你的文件已停止：{dst}'}
        try:
            got = kf8_mod.build(src, dst, file_version=file_version)
        except kf8_mod.Kf8Error as exc:
            return {'error': str(exc)}
        except OSError as exc:
            return {'error': f'写不出文件：{exc.strerror or exc}'}
        self._authorize_product(got.path, got.path.parent)
        return {'ok': True, 'path': str(got.path), 'name': got.path.name, 'size_bytes': got.size_bytes, 'seconds': round(got.seconds, 1), 'record_count': got.record_count, 'text_records': got.text_records, 'chapters': got.chapters, 'file_version': file_version}

    def _export_azw3(self, epub_path: Path, azw3_path: Path) -> dict:
        """把 EPUB 转成 AZW3，返回 ⑤ 页要显示的那一小块数据。

        失败一律转成 {"error": 一句人话}：完成页要能同时说清"EPUB 好了"
        和"AZW3 没成"，而不是整个流程红掉。

        `azw3_path` 是**显式**给的，不再由 `epub_path.with_suffix()` 推算 ——
        仅出 AZW3 时 `epub_path` 是 work 区里的跳板名（`step.epub`），
        按后缀推会推出 `step.azw3`，产物就落到用户看不见的地方去了。

        2026-11-28 起走自研 KF8（`huoban/kf8.py`），不再调外部 Calibre。
        """
        from huoban.azw3 import Azw3Error
        from huoban.azw3 import convert as convert_azw3
        out = azw3_path
        try:
            got = convert_azw3(epub_path, out)
        except Azw3Error as exc:
            return {'error': str(exc)}
        return {'path': str(got.path), 'name': got.path.name, 'size_bytes': got.size_bytes, 'seconds': round(got.seconds, 1)}

    @staticmethod
    def _discard_stage(stage: Path) -> None:
        """解析失败时把暂存目录撤掉（只撤本次新建的、且只撤空的或只含 images/ 的）。

        **不删**：这里做的是 `rmdir` —— 它只能成功于
        空目录，非空会抛 OSError 被吞掉，所以最坏情况是留下一个空目录（与修 M3 前
        一样），绝不会删掉用户数据。图片是解析过程中写进去的，失败时它们也不完整，
        但为稳妥起见：先试 rmdir(images) 再试 rmdir(stage)，任一步失败就停手。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        images = stage / api_mod.IMAGES_DIR
        for target in (images, stage):
            try:
                target.rmdir()
            except OSError:
                continue

    def _run_import_epub(self, job: Job, session: Session) -> None:
        """导入一本 EPUB：读成章节树 → 落产物 → 出摘要。

        与 TXT 那条路的关键区别（docs/gui-design.md 的「EPUB 导入」一节）：
        - **不跑 clean.py**。章节边界由 OPF spine + nav/NCX 白送，编码由 XHTML
          自带声明，目录块与广告行基本不存在 —— 再洗一遍只会把正常排版当脏数据。
        - 插图要落盘（`images/`），打包时再由 `image_dir` 找回来。
        - 产物目录里没有 `clean-report.md`（没洗过），报告是 `report.json`。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        from huoban.epubread import EpubReadError, read_epub_with_report
        work = api_mod.workdir_mod.ensure(session.source)
        stage = api_mod._unique_dir(work, 'import', '')
        img_dir = stage / api_mod.IMAGES_DIR
        try:
            imp = read_epub_with_report(session.source, image_dir=img_dir)
        except EpubReadError as exc:
            self._discard_stage(stage)
            raise InputError(str(exc)) from exc
        except BaseException:
            self._discard_stage(stage)
            raise
        if job.cancel_requested:
            api_mod._recycle(stage)
            raise Cancelled
        book = imp.book
        if not book.title:
            book.title = session.source.stem
        book.source = str(session.source)
        outdir = api_mod._default_outdir(session.source, api_mod.safe_name(book.title) or session.source.stem)
        outdir_was_new = not outdir.exists()
        api_mod.ensure_safe_directory(outdir)
        work_images = work / api_mod.IMAGES_DIR
        if img_dir.is_dir():
            backup: Path | None = None
            if work_images.exists():
                backup = api_mod._unique_dir(work, 'images-old', '')
                try:
                    work_images.rename(backup)
                except OSError as exc:
                    raise InputError(f'旧插图换不下来（{exc.strerror or exc}），这次没有动你已有的图') from exc
            try:
                img_dir.rename(work_images)
            except OSError as exc:
                if backup is not None:
                    try:
                        backup.rename(work_images)
                    except OSError:
                        pass
                raise InputError(f'插图没能换进 work 区（{exc.strerror or exc}），这次导入没有完成') from exc
            if backup is not None:
                api_mod._recycle(backup)
        img_dir = work_images
        self._discard_stage(stage)
        hit = api_mod.conflicts((work / 'book.json', work / 'report.json'), session.source)
        if hit:
            raise SystemExit(f'输出路径与输入文件相同，拒绝写入：{hit[0]}')
        api_mod.save_book(book, work / 'book.json', protect=(session.source,))
        api_mod.atomic_write_text(work / 'report.json', api_mod._dumps(imp.report), inputs=(session.source,))
        api_mod.workdir_mod.write_claim(session.source, outdir)
        session.result = imp
        session.outdir = outdir
        session.work = work
        session.extra['images_dir'] = img_dir if img_dir.is_dir() else None
        cover_file = str(imp.report.get('cover_file') or '').strip()
        session.extra['source_cover'] = str(img_dir / cover_file) if cover_file and (img_dir / cover_file).is_file() else None
        back_file = str(imp.report.get('back_file') or '').strip()
        session.extra['source_back_cover'] = str(img_dir / back_file) if back_file and (img_dir / back_file).is_file() else None
        payload = api_mod._import_summary(imp.report, book, outdir=outdir, report_dir=work)
        try:
            payload['size_bytes'] = session.source.stat().st_size
        except OSError:
            payload['size_bytes'] = 0
        payload['meta'] = api_mod._book_meta(book)
        payload['meta']['has_source_cover'] = bool(session.extra.get('source_cover'))
        payload['meta']['has_source_back'] = bool(session.extra.get('source_back_cover'))
        payload['meta']['source_fonts'] = int(imp.report.get('fonts') or 0)
        payload['glyphs'] = api_mod._book_glyphs(book)
        if job.cancel_requested:
            if outdir_was_new and outdir.is_dir():
                api_mod._recycle(outdir)
            raise Cancelled
        job.payload = payload

    def _cover_for_build(self, session: Session, meta: dict) -> Path | None:
        """按 ④ 页的选择准备封面文件，返回路径给 build_epub 的 cover_path。

        docs/gui-design.md 的「`gui/cover.py` 接口」一节的硬要求：**不给 build_epub 加新参数**。海报写成产物目录里的
        cover.png，路径当 cover_path 传进去，自然复用 `epub._load_cover`
        的扩展名 + 魔数校验；打包层零改动，也不碰 test_epub.py 那条
        "无封面时不应产出 Images/cover.png" 的断言。

        mode 四种：
          - "auto"   ：按队列项画（`cover_look`，九款版式与整幅画同一个队列），落盘 cover.png
          - "image"  ：用户自选图，已在 pick_cover 里归一化落盘 cover_custom.jpg
          - "source" ：用**原书封面**（只有 EPUB 导入那条路有），落盘 cover_source.jpg
          - 其它/缺省 ：无封面，返回 None（阅读器走文字封面页）

        ★ 2026-10-28 修：书名要用 ④ 页用户改过的那个。
          试用反馈第一条就是「封面书名不可自定义」—— 清洗从正文首行猜出来的
          书名经常带着推荐语或广告，用户在 ④ 页改掉了，封面却还用猜的那个。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        mode = str(meta.get('cover_mode') or '').strip()
        if mode not in {'auto', 'image', 'source'}:
            return None
        work = session.work or session.outdir
        if work is None:
            return None
        title = str(meta.get('title') or '').strip()
        if not title:
            title = session.result.book.title if session.result else ''
        author = api_mod._meta_author(meta, session.result.book if session.result else None)
        if mode == 'image':
            picked = session.extra.get('cover_source')
            if not picked:
                return None
            src = Path(picked)
            if not src.is_file():
                return None
            target = work / 'cover_custom.jpg'
            if api_mod.same_file(target, session.source):
                return None
            try:
                if not target.exists() or target.stat().st_mtime < src.stat().st_mtime:
                    api_mod._normalize_cover_image(src, target, protect=(session.source,))
            except Exception:
                return None
            return target if target.is_file() else None
        if mode == 'source':
            picked = session.extra.get('source_cover')
            if not picked:
                return None
            src = Path(picked)
            if not src.is_file():
                return None
            target = work / 'cover_source.jpg'
            if api_mod.same_file(target, session.source):
                return None
            try:
                if not target.exists() or target.stat().st_mtime < src.stat().st_mtime:
                    api_mod._normalize_cover_image(src, target, protect=(session.source,))
            except Exception:
                return None
            return target if target.is_file() else None
        from gui import cover as cover_mod
        if not cover_mod.available():
            return None
        look = meta.get('cover_look')
        look = dict(look) if isinstance(look, dict) and look.get('kind') else None
        try:
            if look is None:
                look = cover_mod.first_look(title)
            data = cover_mod.make_look(look, title, author)
        except Exception:
            return None
        if not data:
            return None
        target = work / 'cover.png'
        if api_mod.same_file(target, session.source):
            return None
        api_mod.atomic_write(target, data, inputs=(session.source,))
        return target

    def _back_for_build(self, session: Session, meta: dict) -> Path | None:
        """按 ④ 页的选择准备封底图，返回路径给 build_epub 的 back_cover。

        封底跟封面是"同一款"的：同一套版式 + 配色（或同一张整幅背景），
        纸纹与底色全跟封面走 —— 翻到最后一页还是这本书的样子，不是另贴一张。
        所以这里的 look 必须与 _cover_for_build 的 auto 分支算出同一个值，
        三行取值逻辑一字不差地照抄（没有抽公共函数：那边还牵着 title/author
        与三种 mode，抽出来要多传四个参数，反而不如摆在一起对照着看）。

        只有**自动配色**这一支才"画"封底。用户自选图 / 用原书封面这两种情况的
        封面是他自己的图，我们不知道它的纸纹与底色，硬画一张米白底的封底贴上
        去，翻开是"别人的封面 + 我们的封底"，比没有封底更难看 —— 所以不画。

        但不画 ≠ 丢掉原书封底（2026-11-09 新增，TODO 0.2.2 第 5 条）：本次
        导入的原书若自带封底，非自动配色时把那张原图**原样贴回去**。封底是
        宣传渠道，回环一轮丢一次是最不该发生的事。原书没有封底才返回 None，
        产物与老版本完全一样。

        失败一律退化成 None 或原书封底：封底是锦上添花，画不出来就不产这一页，
        绝不能因为封底把整本书的打包搞砸。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        source_back = session.extra.get('source_back_cover')
        keep = Path(source_back) if source_back and Path(source_back).is_file() else None
        if str(meta.get('cover_mode') or '').strip() != 'auto':
            return keep
        work = session.work or session.outdir
        if work is None:
            return keep
        title = str(meta.get('title') or '').strip()
        if not title:
            title = session.result.book.title if session.result else ''
        from gui import cover as cover_mod
        if not cover_mod.available():
            return keep
        look = meta.get('cover_look')
        look = dict(look) if isinstance(look, dict) and look.get('kind') else None
        try:
            if look is None:
                look = cover_mod.first_look(title)
            data = cover_mod.make_back_cover(look)
        except Exception:
            return keep
        if not data:
            return keep
        target = work / 'back.png'
        if api_mod.same_file(target, session.source):
            return keep
        try:
            api_mod.atomic_write(target, data, inputs=(session.source,))
        except OSError:
            return keep
        return target
    EXCERPT_SCAN_BYTES = 256 * 1024
    EXCERPT_MAX_ITEMS = 8
    EXCERPT_SNIPPET = 22

    def import_excerpt(self, path: str) -> dict:
        """只读解码拖进来的 TXT 开头一小段，给「正在清洗」那一屏飘真内容。

        等待页以前飘的是 samples/messy.txt 里写死的假广告与假碎行，用户一眼
        认出「不是我的书」。这里在起清洗 worker *之前*同步读文件头：解码 →
        挑出真会被整行删掉的广告行（drop）、真断行对与相邻两行真正文（merge），
        只回送几片短文本，不跑清洗、不写盘、不改输入文件。一个字都不造：
        片断全是原文的截取。干净书没有广告也没有断行时，用相邻两行真正文
        配成一对 —— clean.py 本来就会把这两行并成一段，演的不是假碎行。

        只送几片短文本给本机界面当动画，不写报告、不进任何 AI 会话
        （redact 那条「真书正文不进 AI 会话」管的是外发，界面不出门）。
        只读前 256 KB：大书不该为了一个等待动画把整本读一遍；EPUB 没有裸
        文本行可飘，返回空清单，界面宁可这一屏安静也不拿假字凑数。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        raw = (path or '').strip().strip('"')
        out: dict = {'drop': [], 'merge': []}
        if not raw:
            return out
        try:
            src = Path(raw)
            if not src.is_file() or src.suffix.lower() not in api_mod.TXT_SUFFIXES:
                return out
            with src.open('rb') as fh:
                data = fh.read(self.EXCERPT_SCAN_BYTES)
            if not data:
                return out
            text = api_mod.enc_mod.decode(data, api_mod.enc_mod.best(data).encoding)
        except Exception:
            return out
        lines = text.splitlines()
        n = self.EXCERPT_SNIPPET

        def clean_line(s: str) -> str:
            s = api_mod.re.sub('[\\u200b-\\u200f\\ufeff]', '', s).strip()
            return s[:n]

        def is_body(s: str) -> bool:
            return 4 <= len(s) <= 120 and (not api_mod.match_chapter(s)) and (not api_mod.judge_ad_line(s, 0)) and (not api_mod.re.fullmatch('[\\W\\d_]+', s))
        drop: list[str] = []
        merge: list[list[str]] = []
        used: set[int] = set()
        for i, ln in enumerate(lines):
            s = ln.strip()
            if not s or len(s) > 60:
                continue
            ev = api_mod.judge_ad_line(s, i + 1)
            if ev and ev.get('whole_line') and (len(s) >= 8) and (s not in drop):
                drop.append(clean_line(s))
                used.add(i)
                if len(drop) >= self.EXCERPT_MAX_ITEMS:
                    break
        for i in range(1, len(lines)):
            if len(merge) >= self.EXCERPT_MAX_ITEMS:
                break
            cur, prev = (lines[i].strip(), lines[i - 1].strip())
            if i not in used and i - 1 not in used and is_body(prev) and is_body(cur) and (prev[-1] in '，,、；;：:'):
                pair = [clean_line(prev), clean_line(cur)]
                if all(pair):
                    merge.append(pair)
                    used.add(i)
                    used.add(i - 1)
        for i in range(1, len(lines)):
            if len(merge) >= self.EXCERPT_MAX_ITEMS:
                break
            cur, prev = (lines[i].strip(), lines[i - 1].strip())
            if i not in used and i - 1 not in used and is_body(prev) and is_body(cur):
                pair = [clean_line(prev), clean_line(cur)]
                if all(pair) and pair[0] != pair[1]:
                    merge.append(pair)
                    used.add(i)
                    used.add(i - 1)
        out['drop'] = drop
        out['merge'] = merge
        return out

    def import_file(self, path: str) -> dict:
        """登记一次导入，立刻返回 job_id。真正的活在 worker 里。"""
        raw = (path or '').strip().strip('"')
        if not raw:
            return {'job_id': '', 'error': '没有拿到文件路径'}
        job = self._new_job()
        session = Session(source=Path(raw), adjust=None)
        with self._lock:
            session.state = 'importing'
            session.active_job = job.job_id
            session.aliases.add(job.job_id)
            self._sessions[job.job_id] = session
        self._spawn(job, self._session_worker(session, lambda: self._run_import(job, session), job.job_id))
        return {'job_id': job.job_id}

    def build_epub(self, job_id: str, meta: dict | None=None) -> dict:
        """④ → ⑤：拿这次会话的章节树打成 EPUB。

        正常路径：登记 + 起 worker，立刻返回 `{"job_id": ...}`。

        **撞同名文件时同步回 `{"needs_confirm": True, ...}`**（2026-11-29 开发者定）：
        界面点完「付梓」要还留在 ④ 页弹窗，用户按住确认了才切处理页。如果等 worker
        起来、轮询拿到 needs_confirm 再弹，背景早就是处理页了 —— 那正是用户看到的
        「先闪一下处理页再弹窗」。这一趟不起 worker、不写任何东西，与原来「一个字节
        都不写」的口径一致。

        **同一 Session 同时只许有一个 build**（R4-01）：状态在锁内原子切换，第二次
        调用直接拒绝。原来两个 worker 的同步预检都看不到目标文件，会一起写同一路径，
        都报成功，后者静默盖掉前者。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        with self._lock:
            session = self._sessions.get(job_id)
            if session is None:
                return {'job_id': '', 'error': '这次会话已经不在了，请重新拖一次文件'}
            if session.state == 'building':
                return {'job_id': '', 'error': '这本书正在打包，请等这一次完成'}
            if session.state == 'importing' or session.result is None:
                return {'job_id': '', 'error': '清洗还没完成，稍等一下'}
        payload = dict(meta or {})
        plan = self._build_plan(session, payload)
        if plan['conflict'] and (not self._overwrite_allowed(plan, bool(payload.get('confirm_overwrite')))):
            return {'needs_confirm': True, 'conflict': plan['conflict']}
        lock_targets = list(plan['targets'])
        if not plan['want_epub']:
            lock_targets.append(plan['work'] / api_mod.AZW3_STEP_EPUB)
        lease = TargetLock(lock_targets, blocking=False)
        try:
            lease.acquire()
        except WriteConflict:
            return {'job_id': '', 'error': '这个输出目标正在被另一个任务处理，请等它完成'}
        final_plan = self._build_plan(session, payload)
        final_targets = list(final_plan['targets'])
        if not final_plan['want_epub']:
            final_targets.append(final_plan['work'] / api_mod.AZW3_STEP_EPUB)
        if {api_mod.os.path.normcase(str(p.absolute())) for p in final_targets} != {api_mod.os.path.normcase(str(p.absolute())) for p in lock_targets}:
            lease.release()
            return {'job_id': '', 'error': '输出目标刚发生了变化，请再点一次付梓'}
        if final_plan['conflict'] and (not self._overwrite_allowed(final_plan, bool(payload.get('confirm_overwrite')))):
            lease.release()
            return {'needs_confirm': True, 'conflict': final_plan['conflict']}
        with self._lock:
            if session.state != 'idle':
                lease.release()
                return {'job_id': '', 'error': '这本书正在打包，请等这一次完成'}
            session.state = 'building'
            session.active_job = ''
        job = self._new_job('build')
        job.write_lock = lease
        with self._lock:
            session.active_job = job.job_id
        self._spawn(job, self._session_worker(session, lambda: self._run_build(job, session, payload), job.job_id))
        return {'job_id': job.job_id}

    def cancel(self, job_id: str) -> dict:
        """取消这次任务：界面立刻退回上一屏，后台跑完自己收摊。

        线程掐不断（见 Job.cancel_requested），所以这里只是立旗子、立刻返回 ——
        界面不该等一个"正在取消"的转圈，取消本来就该是瞬间的。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return {'ok': False, 'error': '任务不存在（可能是界面重启了）'}
        if not api_mod._recycle_capable():
            return {'ok': False, 'error': '这台系统没有可用的回收站：取消后已产出的文件会留在原处，不能声称这次没发生。'}
        job.cancel_requested = True
        return {'ok': True}

    def _pop_for_discard(self, job_id: str):
        """锁内检查状态并摘除整个 Session；运行中的会话拒绝拆解，返回错误 dict。"""
        with self._lock:
            session = self._sessions.get(job_id)
            if session is not None and session.state != 'idle':
                return None, {'ok': False, 'error': '这本书还在处理中，请先取消或等它完成再放弃'}
            job = self._jobs.pop(job_id, None)
            if session is not None:
                for key in set(session.aliases) | {k for k, s in self._sessions.items() if s is session}:
                    self._jobs.pop(key, None)
                    self._sessions.pop(key, None)
                session.aliases.clear()
                session.extra.clear()
                session.result = None
            return job, None

    def discard(self, job_id: str) -> dict:
        """结果页上的「取消」：这本书不要了，退回首页，把刚落盘的产物收进回收站。

        与 ② 处理中的取消同义 —— 取消 = 这次没发生。区别只是这边会话已经结束，
        worker 早收摊了，得由界面显式说一声。只收本程序产出的那个 _gui 目录，
        绝不碰输入文件；走回收站，误点还能捞回来（A2）。

        释放的是**整个 Session**，不是传进来的那一个 job id：重跑清洗会在新 id
        下登记同一个 Session，旧 id 为撤销保留着；只 pop 一个键就会留一个永远
        抓着 `CleanResult`（整本正文）与复核缓存的别名（R4-03）。
        仍在 `importing` / `building` 的会话直接拒绝，由先取消或等完成后再清。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        job, refusal = self._pop_for_discard(job_id)
        payload = (job.payload if job else None) or {}
        targets: list[Path] = []
        if payload.get('product'):
            targets.append(Path(str(payload['product'])))
        azw3 = payload.get('azw3') or {}
        if isinstance(azw3, dict) and azw3.get('path'):
            targets.append(Path(str(azw3['path'])))
        seen: set[str] = set()
        leftover: list[str] = []
        for target in targets:
            key = str(target).lower()
            if key in seen:
                continue
            seen.add(key)
            if target.is_file():
                self._revoke_product(target)
                status = api_mod._recycle_status(target)
                if status in (api_mod.RECYCLE_FAILED, api_mod.RECYCLE_UNAVAILABLE):
                    leftover.append(target.name)
        outdir = str(payload.get('outdir') or '')
        if outdir:
            folder = Path(outdir)
            if folder.is_dir() and (not any(folder.iterdir())):
                status = api_mod._recycle_status(folder)
                if status in (api_mod.RECYCLE_FAILED, api_mod.RECYCLE_UNAVAILABLE):
                    leftover.append(folder.name)
        if leftover:
            return {'ok': False, 'error': '这些文件没能送进回收站，还在原处：' + '、'.join(leftover) + '（这台系统可能没有可用的回收站，或文件正被占用）'}
        return refusal or {'ok': True}

    def job_poll(self, job_id: str) -> dict:
        """轮询。只读、无副作用、不算任何东西。"""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return {'done': True, 'error': '任务不存在（可能是界面重启了）', 'error_detail': '', 'error_title': '这个任务找不到了', 'payload': None, 'can_continue': False}
        return {'done': job.done, 'error': job.error, 'error_detail': job.error_detail, 'error_title': job.error_title, 'payload': job.payload, 'can_continue': job.can_continue}

    def _session_of(self, job_id: str):
        """按 job_id 找会话。返回 (session, error)。"""
        with self._lock:
            session = self._sessions.get(job_id)
        if session is None:
            return (None, {'error': '这次会话已经不在了，请重新拖一次文件'})
        if session.result is None:
            return (None, {'error': '清洗还没完成，稍等一下'})
        return (session, None)

    def review(self, job_id: str) -> dict:
        api_mod = __import__('gui.api', fromlist=['*'])
        return api_mod.review_page(self, job_id)

    def review_more(self, job_id: str, key: str, offset: int=0, count: int=REVIEW_PAGE) -> dict:
        api_mod = __import__('gui.api', fromlist=['*'])
        return api_mod.review_more_page(self, job_id, key, offset, count)

    def review_detail(self, job_id: str, key: str, index: int) -> dict:
        api_mod = __import__('gui.api', fromlist=['*'])
        return api_mod.review_detail_page(self, job_id, key, index)

    @staticmethod
    def _adjust_line_bound(session) -> int:
        """_parse_adjust 的原文行数上界：优先 report.lines.total（原文行数口径）。"""
        report = getattr(session.result, 'report', None) or {}
        total = (report.get('lines') or {}).get('total')
        if isinstance(total, int) and not isinstance(total, bool) and total > 0:
            return total
        text = str(getattr(session.result, 'text', '') or '')
        return len(text.splitlines())

    def apply_adjust(self, job_id: str, adjust: dict | None=None) -> dict:
        """③ → ②：带着人工调整重跑一遍清洗。登记 + 起 worker，立刻返回 job_id。

        「调整不丢」（docs/gui-design.md 的「视图」一节要点 3）：新的 adjust 会替换掉会话里那一份，重跑成功后
        ② 页看到的数字就是调整后的。撤销一条 = 前端把那一行从 adjust 里去掉
        再调一次本方法 —— 所以这里收的是**完整的**新 adjust，不是增量。
        待生效 adjust 只交给本次 worker，重洗成功才在锁内提交进 session。
        """
        with self._lock:
            session = self._sessions.get(job_id)
            if session is None:
                return {'job_id': '', 'error': '这次会话已经不在了，请重新拖一次文件'}
            if session.state != 'idle':
                return {'job_id': '', 'error': '这本书正在处理，请等这一次完成'}
            if session.result is None:
                return {'job_id': '', 'error': '清洗还没完成，稍等一下'}
            total_lines = self._adjust_line_bound(session)
        payload = adjust or {}
        if not isinstance(payload, dict):
            return {'job_id': '', 'error': '调整必须是 JSON 对象'}
        try:
            from huoban.clean import _parse_adjust
            _parse_adjust(payload, total_lines)
        except ValueError as exc:
            return {'job_id': '', 'error': f'人工调整有问题：{exc}'}
        next_adjust = payload or None
        with self._lock:
            if session.state != 'idle':
                return {'job_id': '', 'error': '这本书正在处理，请等这一次完成'}
            session.state = 'importing'
        job = self._new_job()
        with self._lock:
            session.active_job = job.job_id
            session.aliases.add(job.job_id)
            session.extra.setdefault('_adjust_jobs', {})[job.job_id] = next_adjust
            self._sessions[job.job_id] = session
        self._spawn(job, self._session_worker(session, lambda: self._run_import(job, session), job.job_id))
        return {'job_id': job.job_id}

    def force_import(self, job_id: str) -> dict:
        """② 页错误出口上的「仍然继续」：明知糊行也照旧清洗一遍。

        默认拒收（OneLineBook）是给大多数人的一道墙 —— 原文没有换行，做出来的
        书没有段落。但规则不可能全对，误判一次就把人挡在门外很难受，所以留这个口子。

        旗子挂在 **Session** 上而不是 adjust 里：重跑走的还是同一条 _run_import，
        而 clean.py 的 adjust 只认 protect_lines / protect_ranges / merge_breaks 三个键，
        多一个就 ValueError。挂上之后同一次会话里的后续重跑（apply_adjust）也不会
        再被拦第二次。
        """
        with self._lock:
            session = self._sessions.get(job_id)
            if session is None:
                return {'job_id': '', 'error': '这次会话已经不在了，请重新拖一次文件'}
            if session.state != 'idle':
                return {'job_id': '', 'error': '这本书正在处理，请等这一次完成'}
        with self._lock:
            if session.state != 'idle':
                return {'job_id': '', 'error': '这本书正在处理，请等这一次完成'}
            session.extra['force_one_line'] = True
            session.state = 'importing'
        job = self._new_job()
        with self._lock:
            session.active_job = job.job_id
            session.aliases.add(job.job_id)
            self._sessions[job.job_id] = session
        self._spawn(job, self._session_worker(session, lambda: self._run_import(job, session), job.job_id))
        return {'job_id': job.job_id}

    def pick_cover(self, job_id: str) -> dict:
        """选一张自己的图当封面（docs/gui-design.md 的「顺带补掉一个现存缺口」一节）。返回归一化后的预览 data_url。

        为什么在导入阶段就归一化：`epub._load_cover` 完全没有缩放与 EXIF 处理，
        手机拍的 4000×3000 JPEG 会原样进包（几十 MB），而且 Orientation 不归一化
        时部分阅读器会把封面横过来。这一层做「EXIF 方向归一 + 保比例缩到
        1650×2200 以内 + 重编码」，清洗/打包层仍然不引 Pillow，纯 CLI 行为不变。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        import webview
        if self._window is None:
            return {'error': '窗口还没准备好，稍等一下再点'}
        try:
            picked = self._window.create_file_dialog(dialog_type=webview.FileDialog.OPEN, allow_multiple=False, file_types=('图片 (*.jpg;*.jpeg;*.png;*.webp;*.bmp;*.gif)', '所有文件 (*.*)'))
        except Exception as exc:
            return {'error': f'{type(exc).__name__}: {exc}'}
        if not picked:
            return {'cancelled': True}
        src = Path(picked[0])
        if not src.is_file():
            return {'error': f'文件不存在：{src}'}
        with self._lock:
            session = self._sessions.get(job_id)
        work = session.work or session.outdir if session is not None else None
        if session is None or work is None:
            return {'error': '这次会话已经不在了，请重新拖一次文件'}
        try:
            data_url = api_mod._normalize_cover_image(src, work / 'cover_custom.jpg', protect=(session.source,))
        except Exception as exc:
            return {'error': f'这张图读不了：{type(exc).__name__}: {exc}'}
        session.extra['cover_source'] = str(src)
        return {'data_url': data_url, 'name': src.name}

    def preview_cover(self, job_id: str, opts: dict | None=None) -> dict:
        """画一张封面预览，返回 data_url（约 100KB PNG，同步算完）。

        docs/gui-design.md 的「后端：`gui/api.py`」一节说 preview_cover 可以同步算：一张 1200×1600 约 119ms，远低于
        "必须起 worker" 的门槛，起线程反而会让用户连点「换一个」时看到错序。

        ★ opts 必须是**位置参数第二项**，不能写成 keyword-only：
          pywebview 的 `js_bridge_call` 把 JS 传的对象当成 `func_params` 里的
          第二个位置参数直接 `func(*func_params)`，写成 `*, template=None`
          会报「takes 2 positional arguments but 3 were given」——
          这是实测踩出来的（`webview/util.py:255`）。

        ★ 2026-10-28 按试用反馈重做：不再分「程序化 / 整幅画」两条路。
          两者合成一个确定性队列（`cover.all_looks`），界面只看见
          「自动生成 / 换一个 / 不要封面 / 选一张图」四个动作。
          opts 里：
            - `look`     ：当前那项（含有 kind/template/theme/background），画它。
                          改书名/作者触发的重画必须带上它：不带就落到
                          下面 `first_look(title)` 那条路，画面跳回队列第一张
            - `step`     ：要"下一个"，配合 `seen` 跳过这次已经给过的
            - `template`/`theme`/`background`：兼容老调用方式，显式指定
            - `title`    ：④ 页用户改过的书名（封面要用它，不是清洗猜的那个）
            - `author`   ：④ 页用户改过的作者，同理
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        from gui import cover as cover_mod
        opts = dict(opts or {})
        step = opts.get('step')
        step = bool(step)
        seen = opts.get('seen')
        seen = [str(x) for x in seen] if isinstance(seen, (list, tuple)) else []
        look = opts.get('look')
        look = dict(look) if isinstance(look, dict) and look.get('kind') else None
        if not cover_mod.available():
            return {'error': '本机 Pillow 不可用，画不了程序化封面'}
        with self._lock:
            session = self._sessions.get(job_id)
        if session is None or session.result is None:
            return {'error': '清洗还没完成，稍等一下'}
        if opts.get('source'):
            src = session.extra.get('source_cover')
            if not src or not Path(src).is_file():
                return {'error': '这本书没有自带封面'}
            try:
                from PIL import Image, ImageOps
                with Image.open(src) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode in ('RGBA', 'LA', 'P'):
                        im = im.convert('RGBA')
                        bg = Image.new('RGB', im.size, (255, 255, 255))
                        bg.paste(im, mask=im.split()[-1])
                        im = bg
                    else:
                        im = im.convert('RGB')
                    im.thumbnail((600, 800), Image.LANCZOS)
                    buf = api_mod.io.BytesIO()
                    im.save(buf, format='PNG', optimize=True)
            except Exception as exc:
                return {'error': f'原书封面读不出来：{type(exc).__name__}: {exc}'}
            return {'data_url': 'data:image/png;base64,' + api_mod._b64(buf.getvalue()), 'look': None, 'look_key': '', 'look_name': '原书封面', 'source': True}
        book = session.result.book
        title = str(opts.get('title') or '').strip() or (book.title or '')
        author = api_mod._meta_author(opts, book)
        try:
            if look is None and (not step):
                look = cover_mod.first_look(title)
            elif step:
                cur = str(opts.get('current') or (cover_mod.look_key(look) if look else '')) or None
                look = cover_mod.next_look(title, cur, seen)
            data = cover_mod.make_look(look, title, author, width=600, height=800, audit=False)
        except Exception as exc:
            return {'error': f'封面没画出来：{type(exc).__name__}: {exc}'}
        if not data:
            return {'error': '封面没画出来'}
        key = cover_mod.look_key(look)
        index = 0
        total = 0
        return {'data_url': 'data:image/png;base64,' + api_mod._b64(data), 'look': look, 'look_key': key, 'look_name': look.get('label') or '', 'index': index, 'total': total, 'template': look.get('template'), 'theme': look.get('theme'), 'background': look.get('background')}

    def pick_file(self) -> dict:
        """点"选文件"时调用。返回单元素列表或空。"""
        import webview
        if self._window is None:
            return {'paths': [], 'error': '窗口还没准备好，稍等一下再点'}
        try:
            picked = self._window.create_file_dialog(dialog_type=webview.FileDialog.OPEN, allow_multiple=False, file_types=('TXT 或 EPUB (*.txt;*.text;*.epub)', '所有文件 (*.*)'))
        except Exception as exc:
            return {'paths': [], 'error': f'{type(exc).__name__}: {exc}'}
        return {'paths': [str(p) for p in picked or []]}

    def pick_dir(self, current: str='') -> dict:
        """选一个输出目录（④ 页「输出到」用）。

        `current` 是当前输入框里的值：对话框从那儿开始找，用户不必每次从
        驱动器根目录点下来。值不合法（被删了/打错了）就退回不指定。
        """
        import webview
        if self._window is None:
            return {'path': '', 'error': '窗口还没准备好，稍等一下再点'}
        start = ''
        try:
            cand = Path((current or '').strip()).expanduser()
            if cand.is_dir():
                start = str(cand)
        except (OSError, ValueError):
            start = ''
        kwargs = dict(dialog_type=webview.FileDialog.FOLDER)
        if start:
            kwargs['directory'] = start
        try:
            picked = self._window.create_file_dialog(**kwargs)
        except Exception as exc:
            return {'path': '', 'error': f'{type(exc).__name__}: {exc}'}
        if not picked:
            return {'path': ''}
        if isinstance(picked, (list, tuple)):
            picked = picked[0] if picked else ''
        return {'path': str(picked)}

    def reveal_in_explorer(self, path: str) -> dict:
        """打开文件所在的目录（docs/gui-design.md 的「后端：`gui/api.py`」一节）。

        给的是文件就打开它所在目录，给目录就直接开。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        target = Path((path or '').strip())
        if not target.exists():
            return {'ok': False, 'error': f'路径不存在：{target}'}
        folder = target if target.is_dir() else target.parent
        try:
            api_mod.platform_layer.open_path(folder)
        except OSError as exc:
            return {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
        return {'ok': True}

    def open_file(self, path: str) -> dict:
        """用系统默认程序打开文件（② 页"查看清洗报告"用）。"""
        api_mod = __import__('gui.api', fromlist=['*'])
        target = Path((path or '').strip())
        if not target.is_file():
            return {'ok': False, 'error': f'文件不存在：{target}'}
        try:
            api_mod.platform_layer.open_path(target)
        except OSError as exc:
            return {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
        return {'ok': True}

    def about_links(self) -> dict:
        """页脚要显示的三条外链地址，`open_url` 白名单的同一份（`todo/0.3.0.md`
        的「【设计】“关于”页重设计」）。

        ui.html 是单文件零外链（`case_ui_has_no_external_links` 钉着），所以地址不写进
        前端，渲染时来这里取；取到的每一条都能被 `open_url` 放行 —— 两处不会漂。

        返回：`{"links": {"xiaohongshu": ..., "github": ..., "ifdian": ...}}`。
        这条没有失败路径（纯数据拷贝，不碰文件、不碰网络），所以不返回 `error`。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        return {'links': dict(api_mod._ABOUT_LINKS)}

    def paste_text(self) -> dict:
        """把剪贴板里的纯文本交给界面（书名 / 作者框的右键「粘贴」）。

        契约定在 `todo/0.3.0.md` 的「书名 / 作者输入框要能右键粘贴」一节，
        是 UI设计肥鱼 与这里的交界件：
        - 成功 `{"text": "..."}`；剪贴板为空或只有非文本 → `{"text": ""}`，**空不是失败**；
        - 读不到 → `{"error": "<人话>"}`，不抛异常、不 print；
        - **可缺省方法**：界面用 `a.paste_text &&` 守卫，缺席时「粘贴」置灰、「全选」照常。

        剪贴板由 Python 读，不押 `navigator.clipboard`（pywebview 没接
        `PermissionRequested`，权限与安全上下文都不确定）。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        try:
            text = api_mod._read_clipboard()
        except OSError as exc:
            return {'error': f'读不到剪贴板：{exc}'}
        return {'text': text if isinstance(text, str) else ''}

    def open_url(self, url: str) -> dict:
        """关于页外链通道（`todo/0.3.0.md` 的「【设计】“关于”页重设计」· 外链通道方案 C）。

        只放行 `_ABOUT_URLS` 里的三条地址，去掉首尾空白后逐字比对：同域名换路径、
        换协议、带 query、换大小写一律不放行。前端负责 preventDefault() + stopPropagation()，
        这里负责「传什么都开不了别的」。

        返回：成功 `{"ok": True}`；失败只有 `{"error": "<人话>"}`（不抛异常、不 print）。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        target = (url or '').strip()
        if not target:
            return {'error': '没有给出要打开的地址'}
        if target not in api_mod._ABOUT_URLS:
            return {'error': '这个地址不在活板的放行清单里，没有打开'}
        try:
            api_mod._open_external(target)
        except OSError as exc:
            return {'error': f'没能打开浏览器：{type(exc).__name__}: {exc}'}
        return {'ok': True}

    def app_info(self) -> dict:
        """启动时调一次：版本号之类的静态信息。

        `azw3` 是"现在能不能导 AZW3"——自研 KF8 是内置能力，现在恒为 True。
        字段保留给界面兼容（旧界面据此决定复选框置不置灰），不再探测外部程序。

        `azw3_tick` 是那个勾的**初值与可否取消**，由偏好里的 `format` 决定
        （`prefs.azw3_checkbox()` 是唯一实现）：
            `{"checked": True,  "locked": True}`  —— 偏好是「只出 AZW3」：
                勾照旧显示为已勾，但点击不改状态（取消就等于什么都不出）。
            `{"checked": True,  "locked": False}` —— 偏好是「EPUB+AZW3」：默认勾上，可取消。
            `{"checked": False, "locked": False}` —— 偏好是「EPUB」：默认不勾。

        **`locked` 只表示「已定、但归偏好页管」，与 `azw3`（能力）是两件事**：
        自研 KF8 是内置能力，`azw3` 现在恒为 True；`locked` 仍按偏好走。
        老界面按能力置灰的那条分支保留着，但对现在的产物不会再触发。

        返回体只加键、不改已有的键：老界面不认识 `azw3_tick` 也不会坏。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        from huoban import __version__ as version
        from huoban.azw3 import available as azw3_available
        loaded = api_mod.prefs_mod.load()
        return {'version': version, 'max_input_mb': api_mod.MAX_INPUT_BYTES // 1024 // 1024, 'theme': loaded['theme'], 'azw3': azw3_available() is not None, 'azw3_tick': api_mod.prefs_mod.azw3_checkbox(loaded['format']), 'prefs': loaded}

    def prefs_load(self) -> dict:
        """读全局偏好（完整五项）。界面打开偏好页时调。

        返回 `{"prefs": {...}}`；读失败由 prefs 层逐项回内置默认，不会抛。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        return {'prefs': api_mod.prefs_mod.load()}

    def prefs_save(self, patch: dict | None=None) -> dict:
        """把界面改过的几项写回偏好文件。

        **写失败不抛**（js_api 契约）：返回 `ok: False`，界面照常显示刚改的值、
        **本次运行仍生效**，只给一句极轻提示。偏好层的第一原则是"配置存不下
        不能把程序弄停"，把"存不下"升级成"整次操作失败"是本末倒置。

        只覆盖认识的那五项（`prefs.DEFAULTS` 的键）；不认识的键连读都不读，
        将来加项也不用改这里。

        **按 patch 字段合并、进程内串行**（R4-02）：整份覆盖会让两个并发调用
        互相盖掉对方的键。合并与落盘都在 `prefs.patch()` 的一把锁里完成。
        """
        api_mod = __import__('gui.api', fromlist=['*'])
        changes = patch if isinstance(patch, dict) else {}
        ok, shown = api_mod.prefs_mod.patch(changes)
        return {'ok': ok, 'prefs': shown}

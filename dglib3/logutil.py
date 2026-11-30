# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import os
import re
import time
import logging
import datetime
from logging.handlers import TimedRotatingFileHandler


class LogTimeContext(object):
    """
    统计一些语句的执行时间

    示例：
        with LogTimeContext('test001', min_sec=10):
            test('001')
    """

    def __init__(self, name, min_sec=0):
        import logging
        self.name = name
        self.min_sec = min_sec
        self.log = logging.getLogger()
        self.tick_start = 0

    def __enter__(self):
        self.tick_start = time.clock()

    def __exit__(self, exc_type, exc_val, exc_tb):
        dt = time.clock() - self.tick_start
        if not self.min_sec or dt >= self.min_sec:
            self.log.debug('%s cost: %.2fms', self.name, dt * 1000)


def log_time(min_sec=0):
    """
    返回一个装饰器，用来统计被装饰的方法的执行时间。

    参数：
        min_sec 超过多少秒才记录到日志，默认0表示不限。

    示例：
        @log_time(min_sec=10)
        def _make_title(self):
            title = util.make_random_title()
            if self.cfg.html_use_encode:
                title = util.transform_string_to_ncr_dec(title)
            elif self.cfg.html_use_xencode:
                title = util.transform_string_to_ncr_hex(title)
            self.content, c = R_TITLE.subn(title, self.content)
            self.log.debug('完成了 %d 处替换。', c)
            return c
    """

    def decorator(func):
        def wrapped(self):
            logger = logging.getLogger()
            t = time.clock()
            func(self)
            dt = (time.clock() - t) * 1000
            if not min_sec or dt >= min_sec:
                logger.debug('%s() cost: %.2fms', func.__name__, dt)

        return wrapped

    return decorator



class ThroughputReporter:
    """高吞吐网络 QPS 及带宽（吞吐量）监控统计工具类"""

    MODE_RECV = "recv"  # 仅统计接收 (RX)
    MODE_SEND = "send"  # 仅统计发送 (TX)
    MODE_BOTH = "both"  # 统计接收与发送 (RX & TX)

    def __init__(
        self,
        log: logging.Logger,
        mode: str = MODE_BOTH,
        interval: float = 1.0,
        level: int = logging.INFO,
    ):
        """
        :param log: 传入的 logging.Logger 实例
        :param mode: 统计模式: 'recv' (仅接收), 'send' (仅发送), 'both' (两者都统计)
        :param interval: 汇报时间间隔（秒），默认 1.0 秒
        :param level: 输出日志的级别，默认 logging.INFO
        """
        self.log = log
        self.mode = mode.lower()
        self.interval = interval
        self.level = level

        # 接收统计
        self._rx_bytes = 0
        self._rx_msgs = 0

        # 发送统计
        self._tx_bytes = 0
        self._tx_msgs = 0

        # 记录起始时间 (使用单调时钟，避免系统时间修改影响)
        self._last_time = time.monotonic()

    def record_recv(self, byte_count: int, msg_count: int = 1) -> None:
        """记录一次（或多条）接收数据并自动检查是否触发输出"""
        self._rx_bytes += byte_count
        self._rx_msgs += msg_count
        self._check_and_report()

    def record_send(self, byte_count: int, msg_count: int = 1) -> None:
        """记录一次（或多条）发送数据并自动检查是否触发输出"""
        self._tx_bytes += byte_count
        self._tx_msgs += msg_count
        self._check_and_report()

    def _check_and_report(self) -> None:
        """检查是否到达统计周期，若是则输出日志并重置计数器"""
        now = time.monotonic()
        elapsed = now - self._last_time

        if elapsed < self.interval:
            return

        # 若当前日志级别未开启，直接跳过计算与格式化
        if not self.log.isEnabledFor(self.level):
            self._reset(now)
            return

        if self.mode == self.MODE_RECV:
            rx_qps = self._rx_msgs / elapsed
            rx_speed = self._format_speed(self._rx_bytes / elapsed)
            self.log.log(self.level, "RX: %0.1f msg/s (%s)", rx_qps, rx_speed)

        elif self.mode == self.MODE_SEND:
            tx_qps = self._tx_msgs / elapsed
            tx_speed = self._format_speed(self._tx_bytes / elapsed)
            self.log.log(self.level, "TX: %0.1f msg/s (%s)", tx_qps, tx_speed)

        else:  # MODE_BOTH
            rx_qps = self._rx_msgs / elapsed
            rx_speed = self._format_speed(self._rx_bytes / elapsed)
            tx_qps = self._tx_msgs / elapsed
            tx_speed = self._format_speed(self._tx_bytes / elapsed)
            self.log.log(
                self.level,
                "RX: %0.1f msg/s (%s) | TX: %0.1f msg/s (%s)",
                rx_qps,
                rx_speed,
                tx_qps,
                tx_speed,
            )

        self._reset(now)

    def _reset(self, now: float) -> None:
        """重置计数器与时间戳"""
        self._rx_bytes = 0
        self._rx_msgs = 0
        self._tx_bytes = 0
        self._tx_msgs = 0
        self._last_time = now

    @staticmethod
    def _format_speed(bytes_per_sec: float) -> str:
        """格式化为易读的 B/s, KB/s, MB/s, GB/s"""
        speed = bytes_per_sec
        for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
            if speed < 1024.0:
                return f"{speed:.2f} {unit}"
            speed /= 1024.0
        return f"{speed:.2f} TB/s"


class DailyFileHandler(TimedRotatingFileHandler):
    """
    所有日志文件名（**含正在写入的当前文件**）都以 .YYYY-MM-DD.log 结尾的按天滚动 Handler，
    例如 prefix="logs/app"（或 "logs/app.log"）生成 `logs/app.2026-11-30.log`，午夜换新文件。

    标准库两个现成 Handler 都做不到这个命名：
    - RotatingFileHandler       按大小切，备份名是 `.1` / `.2`；
    - TimedRotatingFileHandler  按时间切，但滚动名是 `app.log.2026-11-30`
      （日期缀在整个文件名末尾，`.log` 反而落在日期前面）。

    本类借用 TimedRotatingFileHandler 的午夜定时机制（when="midnight"），但 doRollover
    不做重命名：直接把写入目标切到"新日期"的文件名。旧文件本来就自带正确日期，无需改名；
    于是任何时刻看目录，每个日志文件都符合命名约定。

    :param prefix:     日志文件基础路径，可带可不带 .log 扩展名（日期插在根名与扩展名之间）
    :param backupCount: 保留最近 N 天的日志文件，更早的在新一天滚动时删除；0 表示永不清理
    :param encoding:   文件编码，默认 utf-8

    用法：
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[logging.StreamHandler(), DailyFileHandler("logs/app", backupCount=30)],
        )

    实现备注（踩过的坑）：doRollover 里清理过期文件必须放在**新文件创建之后**——
    新文件此刻才在目录里出现，若先清理，"保留最新 backupCount 个"会把多出来的
    名额错给最旧的旧文件（backupCount=2 时 5 个文件只删掉最旧 2 个，多留 1 个）。
    """

    def __init__(self, prefix: str, backupCount: int = 30, encoding: str = "utf-8"):
        # 统一拆出"根名 + 扩展名"，扩展名缺省补 .log（日期插在两者之间）
        abs_prefix = os.path.abspath(prefix)
        root, ext = os.path.splitext(abs_prefix)
        self._root = root
        self._ext = ext or ".log"
        # 滚动清理与标准库不同（匹配自定义文件名），故重写 doRollover，备份策略沿用 backupCount 语义
        super().__init__(self._dated(datetime.date.today()), when="midnight",
                         backupCount=backupCount, encoding=encoding, delay=False)

    def _dated(self, d):
        return "%s.%s%s" % (self._root, d.isoformat(), self._ext)

    def doRollover(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        # rolloverAt 是下一个本地午夜的 epoch 秒数，它落在哪天新文件就叫哪天；
        # 旧文件（含正在写的）名字里已有自己的日期，直接换目标即可，无需重命名。
        self.baseFilename = os.path.abspath(
            self._dated(datetime.date.fromtimestamp(self.rolloverAt))
        )
        if not self.delay:
            self.stream = self._open()
        # 清理必须在**新文件创建之后**做（原因见类 docstring 实现备注）
        if self.backupCount > 0:
            for old in self._expired_files():
                try:
                    os.remove(old)
                except OSError:
                    pass  # 删不掉不阻断滚动（如被占用），下个周期再试
        # —— 以下推进 rolloverAt，逻辑与标准库 TimedRotatingFileHandler.doRollover 一致 ——
        currentTime = int(time.time())
        newRolloverAt = self.computeRollover(currentTime)
        while newRolloverAt <= currentTime:
            newRolloverAt += self.interval
        if not self.utc:  # 本地时区下跨 DST 的钟摆修正（东八区无 DST，纯兜底）
            dstNow = time.localtime(currentTime)[-1]
            dstAtRollover = time.localtime(newRolloverAt)[-1]
            if dstNow != dstAtRollover:
                newRolloverAt += -3600 if dstNow else 3600
        self.rolloverAt = newRolloverAt

    def _expired_files(self):
        """列出超出 backupCount 的旧日期日志文件（按日期从新到旧保留，其余返回待删）。"""
        dir_name = os.path.dirname(self._root)
        prefix = os.path.basename(self._root)
        pat = re.compile(r"^%s\.(\d{4}-\d{2}-\d{2})%s$" % (re.escape(prefix), re.escape(self._ext)))
        dated = []
        try:
            names = os.listdir(dir_name)
        except OSError:
            return []
        for name in names:
            m = pat.match(name)
            if m:
                try:
                    dated.append((datetime.datetime.strptime(m.group(1), "%Y-%m-%d").date(),
                                  os.path.join(dir_name, name)))
                except ValueError:
                    continue  # 日期段非法的文件不纳入清理
        dated.sort(reverse=True)  # 新的在前
        return [path for _, path in dated[self.backupCount:]]
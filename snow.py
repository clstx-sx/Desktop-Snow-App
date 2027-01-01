import sys
import os
import math
import random
import ctypes
import winreg
from ctypes import wintypes
from PyQt6.QtWidgets import QApplication, QWidget, QSystemTrayIcon, QMenu
from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF, QRect
from PyQt6.QtGui import (
    QPainter, QColor, QPainterPath, QLinearGradient, QRadialGradient,
    QPolygonF, QCursor, QPen, QRegion, QPixmap, QIcon, QAction
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

# Built-in Windows API helpers
user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "DesktopSnow"


def get_launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pythonw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    return f'"{pythonw}" "{os.path.abspath(__file__)}"'


def is_autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(enable):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, get_launch_command())
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        pass


class Snowball:
    def __init__(self, x, y, radius=5.0, host=None, offset_x=0.0):
        self.x = float(x)
        self.y = float(y)
        self.r = float(radius)
        self.vx = 0.0
        self.vy = 0.0
        self.host = host
        self.offset_x = float(offset_x)


class Snowman:
    def __init__(self, x, y, radii, host=None, offset_x=0.0):
        self.x = float(x)
        self.y = float(y)
        self.radii = list(radii)
        self.vx = 0.0
        self.vy = 0.0
        self.host = host
        self.offset_x = float(offset_x)
        self.unattended_ticks = 0

    @property
    def tier(self):
        return len(self.radii)

    def ball_centers(self):
        r0 = self.radii[0]
        if len(self.radii) == 2:
            r1 = self.radii[1]
            return [-r0, -(2.0 * r0 + r1 * 0.72)]
        r1, r2 = self.radii[1], self.radii[2]
        c1 = -(2.0 * r0 + r1 * 0.72)
        c2 = -(2.0 * r0 + r1 * 1.44 + r2 * 0.72)
        return [-r0, c1, c2]

    def total_height(self):
        centers = self.ball_centers()
        return abs(centers[-1]) + self.radii[-1]

    def max_radius(self):
        return max(self.radii)


class ThrownSnowball:
    def __init__(self, x, y, vx, vy, target):
        self.x = float(x)
        self.y = float(y)
        self.vx = float(vx)
        self.vy = float(vy)
        self.target = target


class SnowAttacker:
    def __init__(self, start_x, y, target, direction):
        self.x = float(start_x)
        self.y = float(y)
        self.target = target
        self.dir = direction
        self.state = "walking"
        self.wait_ticks = 14
        self.step = 0.0
        self.arm_throw = 0.0
        self.stop_dist = random.randint(105, 145)


class SnowOverlay(QWidget):
    def __init__(self):
        super().__init__()

        self.snow_over_windows = True
        self.enabled = True

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)

        screen = QApplication.primaryScreen().availableGeometry()
        self.screen_x = screen.x()
        self.screen_y = screen.y()
        self.setGeometry(screen)
        self.is_click_through = True

        self.bucket_size = 5
        num_buckets = (self.width() // self.bucket_size) + 2
        self.bottom_pile = [0.0] * num_buckets
        self.max_bottom_pile = 40

        self.open_windows = []
        self.window_piles = {}
        self.prev_windows = {}
        self.max_window_pile = 24

        self.falling_snow = []
        self.snowballs = []
        self.snowmen = []
        self.attacker = None
        self.thrown_balls = []

        self.plow_active = False
        self.plow_x = float(self.width() + 70)
        self.plow_mound = 0.0
        self.plow_phase = 0.0

        pos = QCursor.pos()
        self.prev_mx = pos.x() - self.screen_x
        self.prev_my = pos.y() - self.screen_y
        self.sweep_distance = 0.0
        self.sweep_host = None
        self.rolling_ball = None
        self.rolling_idle_frames = 0
        self.carried_ball = None

        self.flakes = []
        for _ in range(190):
            self.flakes.append([
                random.uniform(0, self.width()),
                random.uniform(0, self.height()),
                random.uniform(1.1, 2.6),
                random.randint(2, 4),
                random.uniform(0, math.tau)
            ])

        self.setup_tray_menu()

        self.anim_timer = QTimer()
        self.anim_timer.timeout.connect(self.tick)
        self.anim_timer.start(30)

        self.win_timer = QTimer()
        self.win_timer.timeout.connect(self.find_open_windows)
        self.win_timer.start(40)

    def make_tray_icon(self, active=True):
        """Windows 11 style minimalist snowflake icon (bright white when ON, dimmed when OFF)."""
        pix = QPixmap(32, 32)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        color = QColor(245, 250, 255) if active else QColor(140, 145, 155, 155)
        pen = QPen(color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)

        cx, cy = 16.0, 16.0
        for deg in range(0, 180, 60):
            rad = math.radians(deg)
            dx, dy = math.cos(rad) * 11.5, math.sin(rad) * 11.5
            p.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))

            # Little snowflake branches
            for sign in (-1, 1):
                bx, by = cx + sign * math.cos(rad) * 7.2, cy + sign * math.sin(rad) * 7.2
                for b_off in (-35, 35):
                    brad = math.radians(deg + b_off)
                    p.drawLine(
                        QPointF(bx, by),
                        QPointF(bx + sign * math.cos(brad) * 3.6, by + sign * math.sin(brad) * 3.6)
                    )

        if not active:
            # Subtle slash when snow is OFF
            p.setPen(QPen(QColor(220, 90, 90, 210), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(6, 26), QPointF(26, 6))

        p.end()
        return QIcon(pix)

    def setup_tray_menu(self):
        self.icon_on = self.make_tray_icon(active=True)
        self.icon_off = self.make_tray_icon(active=False)

        self.tray_icon = QSystemTrayIcon(self.icon_on, self)
        self.tray_icon.activated.connect(self.on_tray_activated)

        self.tray_menu = QMenu()

        self.act_toggle = QAction("Turn Snow Off", self)
        self.act_toggle.triggered.connect(self.toggle_snow)

        self.act_over_win = QAction("Snow Over Windows", self)
        self.act_over_win.setCheckable(True)
        self.act_over_win.setChecked(self.snow_over_windows)
        self.act_over_win.triggered.connect(self.toggle_snow_over_windows)

        act_plow = QAction("Send Snowplough", self)
        act_plow.triggered.connect(self.trigger_plow)

        act_clear = QAction("Clear All Snow", self)
        act_clear.triggered.connect(self.clear_all_snow)

        self.act_autostart = QAction("Start with Windows", self)
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(is_autostart_enabled())
        self.act_autostart.triggered.connect(set_autostart)

        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(self.quit_app)

        self.tray_menu.addAction(self.act_toggle)
        self.tray_menu.addAction(self.act_over_win)
        self.tray_menu.addAction(act_plow)
        self.tray_menu.addAction(act_clear)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(self.act_autostart)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(act_quit)

        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.setToolTip("Desktop Snow: ON (Click to turn off)")
        self.tray_icon.show()

    def on_tray_activated(self, reason):
        # Single left-click toggles snow ON / OFF immediately!
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_snow()

    def toggle_snow(self):
        self.enabled = not self.enabled
        if self.enabled:
            self.show()
            self.anim_timer.start(30)
            self.win_timer.start(40)
            self.tray_icon.setIcon(self.icon_on)
            self.tray_icon.setToolTip("Desktop Snow: ON (Click to turn off)")
            self.act_toggle.setText("Turn Snow Off")
        else:
            self.anim_timer.stop()
            self.win_timer.stop()
            self.hide()
            self.tray_icon.setIcon(self.icon_off)
            self.tray_icon.setToolTip("Desktop Snow: OFF (Click to turn on)")
            self.act_toggle.setText("Turn Snow On")

    def toggle_snow_over_windows(self, checked):
        self.snow_over_windows = checked

    def clear_all_snow(self):
        self.bottom_pile = [0.0] * len(self.bottom_pile)
        for hwnd in self.window_piles:
            self.window_piles[hwnd] = [0.0] * len(self.window_piles[hwnd])
        self.falling_snow.clear()
        self.snowballs.clear()
        self.snowmen.clear()
        self.thrown_balls.clear()
        self.attacker = None
        self.update()

    def trigger_plow(self):
        if not self.enabled:
            self.toggle_snow()
        if not self.plow_active:
            self.plow_active = True
            self.plow_x = float(self.width() + 70)
            self.plow_mound = 5.0

    def quit_app(self):
        self.tray_icon.hide()
        QApplication.instance().quit()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_click_through(True)

    def set_click_through(self, enable):
        if self.is_click_through == enable and self.isVisible():
            return
        self.is_click_through = enable
        hwnd = int(self.winId())
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        base_flags = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if enable:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | base_flags | WS_EX_TRANSPARENT)
        else:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (ex_style | base_flags) & ~WS_EX_TRANSPARENT)

    def find_snowball_at(self, mx, my):
        for sb in reversed(self.snowballs):
            if sb is self.rolling_ball:
                continue
            if math.hypot(mx - sb.x, my - (sb.y - sb.r)) <= sb.r + 7:
                return sb
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            mx = event.position().x()
            my = event.position().y()
            sb = self.find_snowball_at(mx, my)
            if sb is not None:
                self.carried_ball = sb
                self.rolling_ball = None
                self.sweep_distance = 0.0
                sb.host = None
                sb.vx = 0.0
                sb.vy = 0.0
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.carried_ball is not None:
            mx = event.position().x()
            my = event.position().y()
            self.carried_ball.x = float(mx)
            self.carried_ball.y = float(my + self.carried_ball.r)
            self.carried_ball.vx = 0.0
            self.carried_ball.vy = 0.0
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.carried_ball is not None:
            sb = self.carried_ball
            self.carried_ball = None
            self.unsetCursor()
            if not self.try_stack_snowball(sb):
                sb.vx = 0.0
                sb.vy = 1.5
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def is_inside_any_window(self, x, y):
        for _, left, top, right, bottom in self.open_windows:
            if left <= x <= right and top <= y <= bottom:
                return True
        return False

    def is_covered_by_front_window(self, x, y, target_index):
        for i in range(target_index):
            _, left, top, right, bottom = self.open_windows[i]
            if left <= x <= right and top <= y <= bottom:
                return True
        return False

    def dissolve_snowman(self, sm):
        centers = sm.ball_centers()
        for cy, r in zip(centers, sm.radii):
            count = max(14, int(r * 2.2))
            for _ in range(count):
                if len(self.falling_snow) >= 1500:
                    break
                angle = random.uniform(0, math.tau)
                dist = random.uniform(0, r)
                px = sm.x + math.cos(angle) * dist
                py = sm.y + cy + math.sin(angle) * dist
                vx = random.uniform(-2.6, 2.6)
                vy = random.uniform(-3.0, 0.8)
                self.falling_snow.append([float(px), float(py), vx, vy, random.randint(2, 4)])
        if sm in self.snowmen:
            self.snowmen.remove(sm)

    def spawn_snow_puff(self, x, y, count=10):
        for _ in range(count):
            if len(self.falling_snow) >= 1500:
                return
            self.falling_snow.append([
                float(x), float(y),
                random.uniform(-2.0, 2.0), random.uniform(-2.5, -0.4),
                random.randint(2, 4)
            ])

    def try_stack_snowball(self, sb):
        if sb not in self.snowballs:
            return False
        sb_cy = sb.y - sb.r

        for sm in list(self.snowmen):
            top_y = sm.y - sm.total_height()
            if abs(sb.x - sm.x) < (sb.r + sm.max_radius() + 6) and (top_y - sb.r - 12) <= sb_cy <= (sm.y + 4):
                if sm.tier == 2:
                    sm.radii.append(sb.r)
                    sm.unattended_ticks = 0
                    self.spawn_snow_puff(sm.x, sm.y - sm.total_height(), count=10)
                else:
                    self.dissolve_snowman(sm)
                self.snowballs.remove(sb)
                return True

        for other in list(self.snowballs):
            if other is sb or other is self.rolling_ball or other is self.carried_ball:
                continue
            dist = math.hypot(sb.x - other.x, sb_cy - (other.y - other.r))
            if dist < (sb.r + other.r + 8):
                if sb.y < other.y:
                    base, top_ball = other, sb
                else:
                    base, top_ball = sb, other
                self.snowmen.append(
                    Snowman(base.x, base.y + 1, [base.r, top_ball.r], base.host, base.offset_x)
                )
                self.spawn_snow_puff(base.x, base.y - base.r * 2, count=8)
                self.snowballs.remove(sb)
                self.snowballs.remove(other)
                return True

        return False

    def release_snow_range(self, left, top, pile, start_idx, end_idx, fling_vx=0.0, fling_vy=0.0):
        for i in range(max(0, start_idx), min(len(pile), end_idx)):
            h_val = pile[i]
            if h_val < 0.8:
                continue
            count = max(1, int(h_val / 3.0))
            px = left + i * self.bucket_size
            for _ in range(count):
                if len(self.falling_snow) >= 1500:
                    return
                py = top - random.uniform(0, h_val)
                vx = fling_vx + random.uniform(-0.9, 0.9)
                vy = fling_vy + random.uniform(0.4, 2.0)
                self.falling_snow.append([float(px), float(py), vx, vy, random.randint(2, 4)])

    def find_open_windows(self):
        found = []
        own_id = int(self.winId())
        dpr = self.devicePixelRatio()

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def check_window(hwnd, _):
            if hwnd == own_id or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            if user32.GetWindowTextLengthW(hwnd) == 0:
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True

            cloaked = ctypes.c_int(0)
            dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if cloaked.value != 0:
                return True

            rect = wintypes.RECT()
            res = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
            if res != 0:
                user32.GetWindowRect(hwnd, ctypes.byref(rect))

            left = int(rect.left / dpr) - self.screen_x
            top = int(rect.top / dpr) - self.screen_y
            right = int(rect.right / dpr) - self.screen_x
            bottom = int(rect.bottom / dpr) - self.screen_y

            if (right - left) < 80 or (bottom - top) < 50:
                return True

            found.append((hwnd, left, top, right, bottom))
            return True

        user32.EnumWindows(WNDENUMPROC(check_window), 0)
        self.open_windows = found

        active_ids = set()
        for hwnd, left, top, right, bottom in found:
            active_ids.add(hwnd)
            needed = ((right - left) // self.bucket_size) + 2

            if hwnd in self.prev_windows:
                old_l, old_t, old_r, _ = self.prev_windows[hwnd]
                dx = left - old_l
                dy = top - old_t
                dw = (right - left) - (old_r - old_l)
                old_pile = self.window_piles.get(hwnd)

                if abs(dx) <= 2 and abs(dy) <= 2 and old_pile is not None:
                    if dw < -3:
                        self.release_snow_range(old_l, old_t, old_pile, needed, len(old_pile))
                        self.window_piles[hwnd] = old_pile[:needed]
                        for obj in self.snowballs + self.snowmen:
                            if obj.host == hwnd and obj.x > right - 6:
                                obj.host = None
                                obj.vy = 1.0
                    elif dw > 3:
                        self.window_piles[hwnd] = old_pile + [0.0] * max(0, needed - len(old_pile))

                elif abs(dy) <= 2 and abs(right - old_r) <= 2 and abs(dx) > 2 and old_pile is not None:
                    shift = dx // self.bucket_size
                    if shift > 0:
                        self.release_snow_range(old_l, old_t, old_pile, 0, shift)
                        self.window_piles[hwnd] = old_pile[shift:]
                    else:
                        self.window_piles[hwnd] = ([0.0] * (-shift)) + old_pile
                    for obj in self.snowballs + self.snowmen:
                        if obj.host == hwnd:
                            obj.offset_x -= dx
                            if obj.x < left + 6:
                                obj.host = None
                                obj.vy = 1.0

                elif abs(dx) > 3 or abs(dy) > 3:
                    if old_pile and max(old_pile) >= 1.0:
                        fling_vx = max(-7.0, min(7.0, dx * 0.3))
                        fling_vy = max(-4.0, min(2.5, dy * 0.2))
                        self.release_snow_range(old_l, old_t, old_pile, 0, len(old_pile), fling_vx, fling_vy)
                    self.window_piles[hwnd] = [0.0] * needed

                    for obj in self.snowballs + self.snowmen:
                        if obj.host == hwnd:
                            obj.host = None
                            obj.vx = max(-5.0, min(5.0, dx * 0.2))
                            obj.vy = max(-3.0, min(2.0, dy * 0.2))

            if hwnd not in self.window_piles:
                self.window_piles[hwnd] = [0.0] * needed
            elif len(self.window_piles[hwnd]) < needed:
                self.window_piles[hwnd].extend([0.0] * (needed - len(self.window_piles[hwnd])))

            self.prev_windows[hwnd] = (left, top, right, bottom)

        for old_id in list(self.window_piles.keys()):
            if old_id not in active_ids:
                old_pile = self.window_piles.pop(old_id)
                old_pos = self.prev_windows.pop(old_id, None)
                if old_pos and max(old_pile) >= 1.0:
                    self.release_snow_range(old_pos[0], old_pos[1], old_pile, 0, len(old_pile))
                for obj in self.snowballs + self.snowmen:
                    if obj.host == old_id:
                        obj.host = None
                        obj.vy = 1.0

    def add_to_pile(self, pile, bucket, max_height, strength=1.0, taper_edges=False):
        spread = [(-2, 0.25), (-1, 0.6), (0, 1.0), (1, 0.6), (2, 0.25)]
        n = len(pile)
        for offset, amount in spread:
            idx = bucket + offset
            if 0 <= idx < n:
                local_max = max_height
                if taper_edges:
                    edge_dist = min(idx, n - 1 - idx)
                    if edge_dist == 0:
                        local_max = 0.0
                    elif edge_dist == 1:
                        local_max = max_height * 0.4
                    elif edge_dist == 2:
                        local_max = max_height * 0.75
                if pile[idx] < local_max:
                    pile[idx] = min(local_max, pile[idx] + amount * strength)

    def get_snow_surface_at(self, mx, my):
        if self.height() - 52 <= my <= self.height():
            b = max(0, min(int(mx) // self.bucket_size, len(self.bottom_pile) - 1))
            if self.bottom_pile[b] >= 1.5:
                return ("bottom", 0, self.height(), self.width(), self.bottom_pile, b)

        for idx, (hwnd, left, top, right, _) in enumerate(self.open_windows):
            if top <= 5 or top >= self.height():
                continue
            if (left + 6) <= mx <= (right - 6) and (top - 30) <= my <= (top + 10):
                if not self.is_covered_by_front_window(mx, top, idx):
                    pile = self.window_piles.get(hwnd)
                    if pile:
                        b = max(0, min(int(mx - left) // self.bucket_size, len(pile) - 1))
                        if pile[b] >= 1.5:
                            return (hwnd, left, top, right, pile, b)
        return None

    def handle_cursor_controls(self):
        pos = QCursor.pos()
        mx = pos.x() - self.screen_x
        my = pos.y() - self.screen_y
        mvx = mx - self.prev_mx
        mvy = my - self.prev_my
        self.prev_mx, self.prev_my = mx, my

        for sm in self.snowmen:
            if math.hypot(mx - sm.x, my - (sm.y - sm.total_height() * 0.5)) < 100:
                sm.unattended_ticks = 0

        if self.carried_ball is not None:
            self.set_click_through(False)
            return

        hovered = self.find_snowball_at(mx, my)
        if hovered is not None and self.rolling_ball is None:
            self.set_click_through(False)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.sweep_distance = 0.0
            return
        else:
            self.set_click_through(True)
            self.unsetCursor()

        if self.rolling_ball is not None:
            sb = self.rolling_ball
            if sb not in self.snowballs:
                self.rolling_ball = None
                return

            moved_sideways = abs(mvx) >= 1.2
            pulled_away = abs(my - (sb.y - sb.r)) > 55

            if moved_sideways and not pulled_away:
                self.rolling_idle_frames = 0
                if sb.host == "bottom":
                    sb.x = max(sb.r, min(self.width() - sb.r, float(mx)))
                    b = max(0, min(int(sb.x) // self.bucket_size, len(self.bottom_pile) - 1))
                    if self.bottom_pile[b] > 0.5 and sb.r < 20.0:
                        self.bottom_pile[b] = max(0.0, self.bottom_pile[b] - 0.45)
                        sb.r = min(20.0, sb.r + abs(mvx) * 0.045)
                    sb.y = self.height() - self.bottom_pile[b]
                else:
                    win_lookup = {win[0]: win for win in self.open_windows}
                    if sb.host in win_lookup:
                        _, left, top, right, _ = win_lookup[sb.host]
                        sb.x = float(mx)
                        sb.offset_x = sb.x - left
                        if sb.x < left - 2 or sb.x > right + 2:
                            sb.host = None
                            sb.vx = max(-4.0, min(4.0, mvx * 0.3))
                            self.rolling_ball = None
                            return
                        pile = self.window_piles.get(sb.host)
                        if pile:
                            b = max(0, min(int(sb.offset_x) // self.bucket_size, len(pile) - 1))
                            if pile[b] > 0.5 and sb.r < 18.0:
                                pile[b] = max(0.0, pile[b] - 0.45)
                                sb.r = min(18.0, sb.r + abs(mvx) * 0.045)
                            sb.y = top - pile[b]
                    else:
                        self.rolling_ball = None
            else:
                self.rolling_idle_frames += 1
                if self.rolling_idle_frames >= 6 or pulled_away:
                    sb.vx = 0.0
                    self.rolling_ball = None
            return

        surface = self.get_snow_surface_at(mx, my)
        if surface is not None and abs(mvx) >= 1.5 and abs(mvx) > abs(mvy):
            host, left, top, right, pile, b = surface
            if self.sweep_host == host:
                self.sweep_distance += abs(mvx)
            else:
                self.sweep_host = host
                self.sweep_distance = abs(mvx)

            if self.sweep_distance >= 30.0:
                if len(self.snowballs) >= 12:
                    self.snowballs.pop(0)
                y_pos = (self.height() - pile[b]) if host == "bottom" else (top - pile[b])
                offset_x = 0.0 if host == "bottom" else (mx - left)
                new_ball = Snowball(mx, y_pos, radius=5.0, host=host, offset_x=offset_x)
                self.snowballs.append(new_ball)
                self.rolling_ball = new_ball
                self.rolling_idle_frames = 0
                self.sweep_distance = 0.0
        else:
            self.sweep_distance = 0.0
            self.sweep_host = None

    def tick(self):
        h = self.height()
        w = self.width()

        self.handle_cursor_controls()

        for f in self.flakes:
            old_y = f[1]
            f[4] += 0.04
            f[0] = (f[0] + math.sin(f[4]) * 0.35) % w
            f[1] += f[2]
            x, new_y = f[0], f[1]
            landed = False

            for idx, (hwnd, left, top, right, _) in enumerate(self.open_windows):
                if top <= 5 or top >= h:
                    continue
                if left <= x <= right and not self.is_covered_by_front_window(x, top, idx):
                    pile = self.window_piles.get(hwnd)
                    if pile:
                        b = max(0, min(int(x - left) // self.bucket_size, len(pile) - 1))
                        roof = top - pile[b]
                        if old_y <= roof + 3 and new_y >= roof:
                            self.add_to_pile(pile, b, self.max_window_pile, strength=0.75, taper_edges=True)
                            landed = True
                            break

            if not landed:
                b = max(0, min(int(x) // self.bucket_size, len(self.bottom_pile) - 1))
                ground = h - self.bottom_pile[b]
                if new_y >= ground:
                    if self.snow_over_windows or not self.is_inside_any_window(x, ground - 2):
                        self.add_to_pile(self.bottom_pile, b, self.max_bottom_pile, strength=0.7)
                    landed = True

            if landed:
                f[1] = 0.0
                f[0] = random.uniform(0, w)

        still_falling = []
        for p in self.falling_snow:
            old_y = p[1]
            p[3] = min(p[3] + 0.35, 11.0)
            p[0] += p[2]
            p[1] += p[3]
            px, py = p[0], p[1]
            if px < 0 or px >= w:
                continue

            landed = False
            for idx, (hwnd, left, top, right, _) in enumerate(self.open_windows):
                if top <= 5 or top >= h:
                    continue
                if left <= px <= right and not self.is_covered_by_front_window(px, top, idx):
                    pile = self.window_piles.get(hwnd)
                    if pile:
                        b = max(0, min(int(px - left) // self.bucket_size, len(pile) - 1))
                        roof = top - pile[b]
                        if old_y <= roof + 6 and py >= roof:
                            self.add_to_pile(pile, b, self.max_window_pile, strength=0.45, taper_edges=True)
                            landed = True
                            break

            if not landed:
                b = max(0, min(int(px) // self.bucket_size, len(self.bottom_pile) - 1))
                if py >= h - self.bottom_pile[b]:
                    self.add_to_pile(self.bottom_pile, b, self.max_bottom_pile, strength=0.45)
                    landed = True

            if not landed and py < h:
                still_falling.append(p)
        self.falling_snow = still_falling

        win_lookup = {win[0]: win for win in self.open_windows}
        for sb in list(self.snowballs):
            if sb is self.carried_ball or sb is self.rolling_ball:
                continue

            if sb.host is None:
                old_y = sb.y
                sb.vy = min(sb.vy + 0.45, 12.0)
                sb.x += sb.vx
                sb.y += sb.vy

                if self.try_stack_snowball(sb):
                    continue

                for idx, (hwnd, left, top, right, _) in enumerate(self.open_windows):
                    if top <= 15 or top >= h:
                        continue
                    if left <= sb.x <= right and not self.is_covered_by_front_window(sb.x, top, idx):
                        pile = self.window_piles.get(hwnd)
                        if pile:
                            b = max(0, min(int(sb.x - left) // self.bucket_size, len(pile) - 1))
                            roof = top - pile[b]
                            if old_y <= roof + 8 and sb.y >= roof:
                                sb.y = roof
                                sb.vy = 0.0
                                sb.vx *= 0.5
                                sb.host = hwnd
                                sb.offset_x = sb.x - left
                                break

                if sb.host is None:
                    b = max(0, min(int(sb.x) // self.bucket_size, len(self.bottom_pile) - 1))
                    ground = h - self.bottom_pile[b]
                    if sb.y >= ground:
                        sb.y = ground
                        sb.vy = 0.0
                        sb.vx *= 0.5
                        sb.host = "bottom"

            elif sb.host == "bottom":
                sb.x += sb.vx
                sb.vx *= 0.85
                if 0 <= sb.x < w:
                    b = max(0, min(int(sb.x) // self.bucket_size, len(self.bottom_pile) - 1))
                    sb.y = h - self.bottom_pile[b]

            elif sb.host in win_lookup:
                _, left, top, right, _ = win_lookup[sb.host]
                sb.offset_x += sb.vx
                sb.vx *= 0.85
                sb.x = left + sb.offset_x
                if sb.x < left - 2 or sb.x > right + 2:
                    sb.host = None
                else:
                    pile = self.window_piles.get(sb.host)
                    if pile:
                        b = max(0, min(int(sb.offset_x) // self.bucket_size, len(pile) - 1))
                        sb.y = top - pile[b]

            if sb in self.snowballs and (sb.x < -30 or sb.x > w + 30 or sb.y > h + 30):
                self.snowballs.remove(sb)

        kept_snowmen = []
        for sm in self.snowmen:
            if sm.host is None:
                old_y = sm.y
                sm.vy = min(sm.vy + 0.45, 12.0)
                sm.x += sm.vx
                sm.y += sm.vy

                for idx, (hwnd, left, top, right, _) in enumerate(self.open_windows):
                    if top <= 50 or top >= h:
                        continue
                    if (left + 14) <= sm.x <= (right - 14) and not self.is_covered_by_front_window(sm.x, top, idx):
                        pile = self.window_piles.get(hwnd)
                        if pile:
                            b = max(0, min(int(sm.x - left) // self.bucket_size, len(pile) - 1))
                            roof = top - pile[b] + 1
                            if old_y <= roof + 8 and sm.y >= roof:
                                sm.y = roof
                                sm.vx = 0.0
                                sm.vy = 0.0
                                sm.host = hwnd
                                sm.offset_x = sm.x - left
                                break

                if sm.host is None:
                    b = max(0, min(int(sm.x) // self.bucket_size, len(self.bottom_pile) - 1))
                    ground = h - self.bottom_pile[b] + 1
                    if sm.y >= ground:
                        sm.y = ground
                        sm.vx = 0.0
                        sm.vy = 0.0
                        sm.host = "bottom"

            elif sm.host == "bottom":
                b = max(0, min(int(sm.x) // self.bucket_size, len(self.bottom_pile) - 1))
                sm.y = h - self.bottom_pile[b] + 1
                sm.unattended_ticks += 1

            elif sm.host in win_lookup:
                _, left, top, _, _ = win_lookup[sm.host]
                pile = self.window_piles.get(sm.host)
                if pile:
                    b = max(0, min(int(sm.offset_x) // self.bucket_size, len(pile) - 1))
                    sm.x = left + sm.offset_x
                    sm.y = top - pile[b] + 1
                    sm.unattended_ticks += 1

            if sm.unattended_ticks >= 330 and self.attacker is None:
                from_left = sm.x > w * 0.5
                start_x = -30 if from_left else w + 30
                direction = 1 if from_left else -1
                self.attacker = SnowAttacker(start_x, h, sm, direction)
                sm.unattended_ticks = 0

            if 0 <= sm.x <= w and sm.y <= h + 20:
                kept_snowmen.append(sm)
        self.snowmen = kept_snowmen

        if self.attacker is not None:
            a = self.attacker
            a.step += 0.28
            if a.arm_throw > 0:
                a.arm_throw = max(0.0, a.arm_throw - 0.14)

            b = max(0, min(int(a.x) // self.bucket_size, len(self.bottom_pile) - 1))
            a.y = h - self.bottom_pile[b]

            if a.state == "walking":
                if a.target not in self.snowmen:
                    a.state = "leaving"
                else:
                    dx = a.target.x - a.x
                    a.dir = 1 if dx >= 0 else -1
                    if abs(dx) > a.stop_dist:
                        a.x += a.dir * 2.8
                    else:
                        a.state = "throwing"
                        a.wait_ticks = 14

            elif a.state == "throwing":
                if a.target not in self.snowmen:
                    a.state = "leaving"
                else:
                    a.wait_ticks -= 1
                    if a.wait_ticks <= 0:
                        t = 22.0
                        g = 0.35
                        sx = a.x + a.dir * 8
                        sy = a.y - 20
                        tx = a.target.x
                        ty = a.target.y - a.target.total_height() * 0.5
                        vx = (tx - sx) / t
                        vy = (ty - sy - 0.5 * g * t * t) / t
                        self.thrown_balls.append(ThrownSnowball(sx, sy, vx, vy, a.target))
                        a.arm_throw = 1.0
                        a.state = "leaving"

            elif a.state == "leaving":
                a.x -= a.dir * 3.0
                if a.x < -60 or a.x > w + 60:
                    self.attacker = None

        kept_thrown = []
        for tb in self.thrown_balls:
            tb.vy += 0.35
            tb.x += tb.vx
            tb.y += tb.vy
            hit = False
            if tb.target in self.snowmen:
                sm = tb.target
                if abs(tb.x - sm.x) < (sm.max_radius() + 10) and (sm.y - sm.total_height() - 8) <= tb.y <= (sm.y + 6):
                    self.dissolve_snowman(sm)
                    hit = True
            if not hit and 0 <= tb.x <= w and tb.y < h:
                kept_thrown.append(tb)
        self.thrown_balls = kept_thrown

        avg_bottom = sum(self.bottom_pile) / max(1, len(self.bottom_pile))
        max_bottom = max(self.bottom_pile) if self.bottom_pile else 0.0
        if not self.plow_active and (avg_bottom >= 13.0 or max_bottom >= 26.0):
            self.trigger_plow()

        if self.plow_active:
            self.plow_x -= 2.6
            self.plow_phase += 0.38
            blade_x = int(self.plow_x - 32)
            scooped = 0.0

            for bx in range(blade_x - 10, blade_x + 12, self.bucket_size):
                if 0 <= bx < w:
                    b = min(bx // self.bucket_size, len(self.bottom_pile) - 1)
                    if self.bottom_pile[b] > 0.6:
                        scooped += self.bottom_pile[b]
                        if len(self.falling_snow) < 1500 and random.random() < 0.65:
                            self.falling_snow.append([
                                float(bx - 4), float(h - max(6.0, self.plow_mound * 0.85)),
                                random.uniform(-3.6, -1.4), random.uniform(-3.6, -1.0),
                                random.randint(2, 4)
                            ])
                        self.bottom_pile[b] = 0.0

            if scooped > 0:
                self.plow_mound = min(24.0, self.plow_mound + scooped * 0.08)
            else:
                self.plow_mound = max(6.0, self.plow_mound - 0.08)

            for sb in list(self.snowballs):
                if sb.host == "bottom" and sb is not self.carried_ball and abs(sb.x - blade_x) < 20:
                    self.plow_mound = min(24.0, self.plow_mound + 3.0)
                    self.snowballs.remove(sb)
            for sm in list(self.snowmen):
                if sm.host == "bottom" and abs(sm.x - blade_x) < 20:
                    self.dissolve_snowman(sm)

            if self.plow_x < -120:
                self.plow_active = False
                self.plow_mound = 0.0

        self.update()

    def draw_smooth_snowbank(self, painter, left, base_y, right, pile):
        if not pile or max(pile) < 1.0:
            return
        max_h = max(pile)
        pts = [QPointF(min(left + i * self.bucket_size, right), base_y - v) for i, v in enumerate(pile)]
        path = QPainterPath()
        path.moveTo(left, base_y)
        path.lineTo(pts[0])
        for i in range(len(pts) - 1):
            path.quadTo(pts[i], (pts[i] + pts[i + 1]) * 0.5)
        path.lineTo(pts[-1])
        path.lineTo(right, base_y)
        path.closeSubpath()

        grad = QLinearGradient(0, base_y - max_h, 0, base_y)
        grad.setColorAt(0.0, QColor(255, 255, 255, 250))
        grad.setColorAt(1.0, QColor(210, 228, 248, 240))
        painter.setBrush(grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(path)

    def draw_snowball(self, painter, sb):
        r = sb.r
        grad = QRadialGradient(sb.x - r * 0.3, sb.y - r - r * 0.3, r * 1.4)
        grad.setColorAt(0.0, QColor(255, 255, 255))
        grad.setColorAt(1.0, QColor(200, 220, 242))
        painter.setBrush(grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(sb.x, sb.y - r), r, r)

    def draw_snowman(self, painter, sm):
        painter.save()
        painter.translate(sm.x, sm.y)
        centers = sm.ball_centers()

        def draw_ball(cy, r):
            grad = QRadialGradient(-r * 0.3, cy - r * 0.3, r * 1.4)
            grad.setColorAt(0.0, QColor(255, 255, 255))
            grad.setColorAt(1.0, QColor(210, 225, 242))
            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, cy), r, r)

        if sm.tier == 2:
            c0, c1 = centers
            r0, r1 = sm.radii
            painter.setPen(QPen(QColor(110, 72, 42), max(1.6, r0 * 0.16)))
            painter.drawLine(QPointF(-r0 * 0.8, c0 - r0 * 0.2), QPointF(-r0 * 1.7, c0 - r0 * 0.85))
            painter.drawLine(QPointF(r0 * 0.8, c0 - r0 * 0.2), QPointF(r0 * 1.7, c0 - r0 * 0.85))

            draw_ball(c0, r0)
            draw_ball(c1, r1)

            eye_r = max(1.0, r1 * 0.15)
            painter.setBrush(QColor(30, 35, 45))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(-r1 * 0.34, c1 - r1 * 0.18), eye_r, eye_r)
            painter.drawEllipse(QPointF(r1 * 0.34, c1 - r1 * 0.18), eye_r, eye_r)
        else:
            c0, c1, c2 = centers
            r0, r1, r2 = sm.radii
            painter.setPen(QPen(QColor(110, 72, 42), max(1.6, r1 * 0.18)))
            painter.drawLine(QPointF(-r1 * 0.8, c1 - r1 * 0.15), QPointF(-r1 * 1.85, c1 - r1 * 0.8))
            painter.drawLine(QPointF(r1 * 0.8, c1 - r1 * 0.15), QPointF(r1 * 1.85, c1 - r1 * 0.8))

            draw_ball(c0, r0)
            draw_ball(c1, r1)
            draw_ball(c2, r2)

            neck_y = c2 + r2 * 0.72
            scarf_w = max(r1, r2) * 1.7
            scarf_h = max(3.2, r2 * 0.45)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(220, 45, 45))
            painter.drawRoundedRect(QRectF(-scarf_w * 0.5, neck_y - scarf_h * 0.5, scarf_w, scarf_h), 2, 2)
            painter.drawRoundedRect(QRectF(scarf_w * 0.18, neck_y, scarf_h * 0.9, r1 * 1.05), 1.5, 1.5)

            eye_r = max(1.0, r2 * 0.15)
            btn_r = max(1.0, r1 * 0.13)
            painter.setBrush(QColor(30, 35, 45))
            painter.drawEllipse(QPointF(-r2 * 0.34, c2 - r2 * 0.2), eye_r, eye_r)
            painter.drawEllipse(QPointF(r2 * 0.34, c2 - r2 * 0.2), eye_r, eye_r)
            painter.drawEllipse(QPointF(0, c1 - r1 * 0.1), btn_r, btn_r)
            painter.drawEllipse(QPointF(0, c1 + r1 * 0.35), btn_r, btn_r)

            painter.setBrush(QColor(245, 130, 32))
            painter.drawPolygon(QPolygonF([
                QPointF(0, c2 + r2 * 0.05),
                QPointF(r2 * 0.95, c2 + r2 * 0.18),
                QPointF(0, c2 + r2 * 0.28)
            ]))

        painter.restore()

    def draw_attacker(self, painter, a):
        painter.save()
        bounce = abs(math.sin(a.step)) * 3.0 if a.state != "throwing" else 0.0
        painter.translate(a.x, a.y - bounce)
        if a.dir < 0:
            painter.scale(-1, 1)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(235, 245, 255))
        painter.drawEllipse(QPointF(0, -16), 14, 16)

        stride = math.sin(a.step) * 3.5 if a.state != "throwing" else 0.0
        painter.setBrush(QColor(95, 125, 165))
        painter.drawEllipse(QPointF(-5 - stride, -2.5), 4.2, 2.8)
        painter.drawEllipse(QPointF(5 + stride, -2.5), 4.2, 2.8)

        painter.setBrush(QColor(150, 175, 205))
        painter.drawPolygon(QPolygonF([QPointF(-8, -29), QPointF(-12, -36), QPointF(-4, -31)]))
        painter.drawPolygon(QPolygonF([QPointF(8, -29), QPointF(12, -36), QPointF(4, -31)]))

        painter.setBrush(QColor(115, 168, 222))
        painter.drawRoundedRect(QRectF(-7.5, -26, 15, 10), 4.5, 4.5)

        painter.setBrush(QColor(25, 30, 45))
        painter.drawEllipse(QPointF(-2.5, -22), 1.5, 1.5)
        painter.drawEllipse(QPointF(3.8, -22), 1.5, 1.5)

        arm_angle = -60 * a.arm_throw if a.arm_throw > 0 else 15
        painter.save()
        painter.translate(7, -17)
        painter.rotate(arm_angle)
        painter.setBrush(QColor(218, 234, 250))
        painter.drawRoundedRect(QRectF(0, -3, 11, 6), 3, 3)
        if a.state == "throwing":
            painter.setBrush(QColor(255, 255, 255))
            painter.drawEllipse(QPointF(12, 0), 3.8, 3.8)
        painter.restore()

        painter.restore()

    def draw_snowplow(self, painter, x, base_y):
        painter.save()
        jiggle = math.sin(self.plow_phase * 2.2) * 0.55
        painter.translate(x, base_y)
        painter.setPen(Qt.PenStyle.NoPen)

        if self.plow_mound > 1.0:
            m = self.plow_mound
            cx = -37.0 - m * 0.45
            mound_grad = QRadialGradient(cx - m * 0.2, -m * 0.95, m * 1.45)
            mound_grad.setColorAt(0.0, QColor(255, 255, 255, 252))
            mound_grad.setColorAt(0.75, QColor(232, 242, 252, 245))
            mound_grad.setColorAt(1.0, QColor(198, 218, 240, 235))
            painter.setBrush(mound_grad)
            painter.drawEllipse(QPointF(cx, -m * 0.72), m * 0.88, m * 0.76)
            painter.drawEllipse(QPointF(cx - m * 0.55, -m * 0.36), m * 0.62, m * 0.42)
            painter.drawEllipse(QPointF(cx + m * 0.35, -m * 0.42), m * 0.52, m * 0.44)

        painter.setBrush(QColor(82, 90, 102))
        painter.drawRoundedRect(QRectF(-30, -13 + jiggle, 12, 3.6), 1.5, 1.5)

        blade = QPainterPath()
        blade.moveTo(-31, -22 + jiggle)
        blade.quadTo(-39, -12 + jiggle, -37, -1)
        blade.lineTo(-30, -1)
        blade.quadTo(-31, -11 + jiggle, -26, -20 + jiggle)
        blade.closeSubpath()
        painter.setBrush(QColor(248, 186, 20))
        painter.drawPath(blade)
        painter.setBrush(QColor(225, 232, 240))
        painter.drawRoundedRect(QRectF(-35.5, -17 + jiggle, 3.5, 14), 1.5, 1.5)

        body_grad = QLinearGradient(0, -36, 0, -9)
        body_grad.setColorAt(0.0, QColor(255, 214, 52))
        body_grad.setColorAt(0.55, QColor(248, 188, 22))
        body_grad.setColorAt(1.0, QColor(226, 154, 12))
        painter.setBrush(body_grad)
        painter.drawRoundedRect(QRectF(-21, -23 + jiggle, 44, 13.5), 4.5, 4.5)
        painter.drawRoundedRect(QRectF(-13, -35 + jiggle, 25, 15), 4.5, 4.5)

        painter.setBrush(QColor(255, 248, 195))
        painter.drawRoundedRect(QRectF(-22, -20 + jiggle, 3, 4.5), 1.2, 1.2)

        painter.setBrush(QColor(48, 62, 82))
        painter.drawRoundedRect(QRectF(-10.5, -32.2 + jiggle, 15, 9.5), 2.5, 2.5)
        painter.setBrush(QColor(115, 155, 195, 110))
        painter.drawRoundedRect(QRectF(-9.2, -31.2 + jiggle, 5.5, 7.2), 1.5, 1.5)

        glow_on = math.sin(self.plow_phase * 1.4) > -0.15
        if glow_on:
            glow = QRadialGradient(-1, -37.5 + jiggle, 9.5)
            glow.setColorAt(0.0, QColor(255, 180, 35, 185))
            glow.setColorAt(1.0, QColor(255, 150, 10, 0))
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(-1, -37.5 + jiggle), 9.5, 9.5)
        painter.setBrush(QColor(255, 145, 20) if glow_on else QColor(210, 105, 15))
        painter.drawRoundedRect(QRectF(-3.8, -39.2 + jiggle, 5.6, 4.5), 2.2, 2.2)

        painter.setBrush(QColor(42, 46, 54))
        painter.drawRoundedRect(QRectF(-22, -11.2, 46, 11.2), 5.6, 5.6)

        wobble = math.sin(self.plow_phase) * 0.55
        for rx in (-15.5, -5.0, 5.5, 16.0):
            painter.setBrush(QColor(242, 246, 250))
            painter.drawEllipse(QPointF(rx, -5.6), 3.6, 3.6)
            painter.setBrush(QColor(150, 160, 172))
            painter.drawEllipse(QPointF(rx + wobble * 0.5, -5.6), 1.1, 1.1)

        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        for x, y, _, size, _ in self.flakes:
            inside_win = self.is_inside_any_window(x, y)
            if inside_win and not self.snow_over_windows:
                continue
            alpha = 115 if inside_win else 215
            painter.setBrush(QColor(255, 255, 255, alpha))
            painter.drawEllipse(int(x), int(y), size, size)

        painter.setBrush(QColor(245, 250, 255, 235))
        for x, y, _, _, size in self.falling_snow:
            painter.drawEllipse(int(x), int(y), size, size)

        full_region = QRegion(QRect(0, 0, self.width(), self.height()))
        for idx in range(len(self.open_windows) - 1, -1, -1):
            hwnd, left, top, right, _ = self.open_windows[idx]
            if not (5 < top < self.height()):
                continue
            pile = self.window_piles.get(hwnd)
            if not pile or max(pile) < 1.0:
                continue
            visible_region = QRegion(full_region)
            for front_i in range(idx):
                _, fl, ft, fr, fb = self.open_windows[front_i]
                visible_region = visible_region.subtracted(QRegion(QRect(fl, ft, fr - fl, fb - ft)))
            painter.setClipRegion(visible_region)
            self.draw_smooth_snowbank(painter, left, top, right, pile)

        painter.setClipping(False)

        self.draw_smooth_snowbank(painter, 0, self.height(), self.width(), self.bottom_pile)

        for sb in self.snowballs:
            self.draw_snowball(painter, sb)
        for sm in self.snowmen:
            self.draw_snowman(painter, sm)
        if self.attacker is not None:
            self.draw_attacker(painter, self.attacker)

        painter.setBrush(QColor(255, 255, 255))
        for tb in self.thrown_balls:
            painter.drawEllipse(QPointF(tb.x, tb.y), 3.6, 3.6)

        if self.plow_active:
            self.draw_snowplow(painter, self.plow_x, self.height())


SERVER_NAME = "DesktopSnowSingleInstance"

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

# Prevent duplicate tray icons if launched twice; just toggle ON/OFF instead
socket = QLocalSocket()
socket.connectToServer(SERVER_NAME)
if socket.waitForConnected(250):
    socket.write(b"TOGGLE")
    socket.flush()
    socket.waitForBytesWritten(250)
    socket.disconnectFromServer()
    sys.exit(0)

QLocalServer.removeServer(SERVER_NAME)
server = QLocalServer()
server.listen(SERVER_NAME)

window = SnowOverlay()


def handle_relaunch():
    conn = server.nextPendingConnection()
    if conn:
        conn.waitForReadyRead(200)
        if bytes(conn.readAll()) == b"TOGGLE":
            window.toggle_snow()
        conn.close()


server.newConnection.connect(handle_relaunch)
app.aboutToQuit.connect(server.close)
window.show()
sys.exit(app.exec())
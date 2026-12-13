# -*- coding: utf-8 -*-
r"""
muse_reg_proxy.py —— Muse(muse.ai) 注册脚本【网页代理版 / GitHub Actions】

和直连版 muse_reg_gh.py 的唯一区别：入口走 shifter.io 免费网页代理，
muse 页面在代理的 iframe 里，所有元素操作都要先拿到 muse 那个 frame。

  * 代理地址：https://shifter.io/cn/web-proxy/browse?url=https%3A%2F%2Fmuse.ai%2F&country=xx
  * 代理会先插一个 cap 验证码（checkbox），要点掉才会加载目标站
  * 代理超时/白屏时自动 reload 重试（最多 3 次），不空等
  * 代理里的「后退」是页面上的按钮（aria-label=后退），不是浏览器返回
  * 其余流程（收码、生日、姓名、邀请码、英语对话）与直连版完全一致

环境变量：
  TARGET_EMAIL   要注册的邮箱
  MAIL_USER      收码邮箱（163）
  MAIL_PASS      163 IMAP 授权码
  ENTRY          固定 proxy（本文件默认值），保留变量仅为兼容
  COUNTRY        代理节点 tw(默认) | hk | jp | sg | us

退出码：0 成功 / 1 被拒·风控 / 2 无验证码 / 3 Continue 不亮 / 4 环境问题
"""
import os
import re
import sys
import json
import time
import random
import email
import imaplib
from email.header import decode_header

# Windows runner 控制台默认 cp1252，中文日志会抛 UnicodeEncodeError，强制 utf-8
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# ============================ 配置 ============================
TARGET_EMAIL = os.environ.get('TARGET_EMAIL', '').strip()
MAIL_USER = os.environ.get('MAIL_USER', '').strip()
MAIL_PASS = os.environ.get('MAIL_PASS', '').strip()
MAIL_HOST = 'imap.163.com'

ENTRY = os.environ.get('ENTRY', 'proxy').strip() or 'proxy'   # 本文件固定 proxy
COUNTRY = (os.environ.get('COUNTRY') or 'tw').strip()          # 台湾节点历史成功率最高
SHOT_DIR = 'shots'
LOG_DIR = 'coco'

PROXY = 'https://shifter.io/cn/web-proxy/browse?url=https%3A%2F%2Fmuse.ai%2F&country={c}'
MUSE_URL = 'https://muse.ai/'

BIRTH = ('June', '13', '2000')
FIRST_POOL = [
    'Adam', 'Alan', 'Andrew', 'Austin', 'Ben', 'Brandon', 'Brian', 'Caleb',
    'Chris', 'Daniel', 'David', 'Derek', 'Dylan', 'Eric', 'Ethan', 'Evan',
    'Frank', 'George', 'Henry', 'Ian', 'Jack', 'Jacob', 'James', 'Jason',
    'Jeremy', 'John', 'Jordan', 'Justin', 'Kevin', 'Kyle', 'Leo', 'Liam',
    'Lucas', 'Mark', 'Martin', 'Mason', 'Matthew', 'Michael', 'Nathan',
    'Nicholas', 'Noah', 'Owen', 'Patrick', 'Paul', 'Peter', 'Philip',
    'Richard', 'Robert', 'Ryan', 'Scott', 'Sean', 'Simon', 'Stephen',
    'Thomas', 'Tyler', 'Victor', 'Vincent', 'Walter', 'William', 'Zach',
]
LAST_POOL = [
    'Adams', 'Allen', 'Anderson', 'Baker', 'Barnes', 'Bell', 'Bennett',
    'Brooks', 'Brown', 'Butler', 'Campbell', 'Carter', 'Clark', 'Collins',
    'Cook', 'Cooper', 'Cox', 'Davis', 'Edwards', 'Evans', 'Fisher', 'Foster',
    'Garcia', 'Gibson', 'Graham', 'Grant', 'Gray', 'Green', 'Hall', 'Harris',
    'Hayes', 'Hill', 'Holmes', 'Howard', 'Hughes', 'Hunt', 'Jackson',
    'Jenkins', 'Johnson', 'Kelly', 'Kennedy', 'King', 'Knight', 'Lane',
    'Lee', 'Lewis', 'Long', 'Lopez', 'Martin', 'Mason', 'Matthews', 'Miller',
    'Mills', 'Mitchell', 'Moore', 'Morgan', 'Morris', 'Murphy', 'Murray',
    'Nelson', 'Newman', 'Nichols', 'Oliver', 'Olson', 'Parker', 'Patterson',
    'Perry', 'Peters', 'Peterson', 'Phillips', 'Pierce', 'Porter', 'Powell',
    'Price', 'Reed', 'Reynolds', 'Rice', 'Richards', 'Richardson', 'Riley',
    'Roberts', 'Robinson', 'Rogers', 'Ross', 'Russell', 'Sanders', 'Scott',
    'Shaw', 'Simmons', 'Simpson', 'Smith', 'Snyder', 'Spencer', 'Stanley',
    'Stevens', 'Stewart', 'Stone', 'Sullivan', 'Taylor', 'Thomas', 'Thompson',
    'Turner', 'Walker', 'Wallace', 'Walsh', 'Ward', 'Warren', 'Watson',
    'Weaver', 'Webb', 'Wells', 'West', 'Wheeler', 'White', 'Williams',
    'Willis', 'Wilson', 'Woods', 'Wright', 'Young',
]

CODE_WAIT = 300        # 用户要求：5 分钟收不到码即判定失败结束，不长时间空等
RESEND_WAIT = 0        # 0 = 不点 Resend、不追加等待
FIRST, LAST = 'Kevin', 'Luo'     # main 里会随机覆盖

# 直连模式下 muse 的表单结构未经实测，多写几个兜底 selector
EMAIL_SELECTORS = [
    'css:input[placeholder="Mobile number or email"]',
    'css:input[aria-label="Mobile number or email"]',
    'css:input[aria-label="Email address or mobile number"]',
    'css:input[aria-label="Email address"]',
    'css:input[aria-label="Email"]',
    'css:input[name="email"]',
    'css:input[id="email"]',
    'css:input[type="email"]',
    'css:input[autocomplete="username"]',
    'css:input[type="text"]',
]
CODE_SELECTORS = [
    'css:input[aria-label="6-digit security code"]',
    'css:input[autocomplete="one-time-code"]',
    'css:input[inputmode="numeric"]',
    'css:input[placeholder="6-digit code"]',
    'css:input[aria-label="Code"]',
]

# 直连入口候选：首页可能只是营销页，需要再往下跳
ENTRY_URLS = [
    'https://muse.ai/',
    'https://www.muse.ai/',
    'https://muse.ai/login',
]

T0 = time.time()
_logfile = None


def log(*a):
    line = '[%6.1fs] %s' % (time.time() - T0, ' '.join(str(x) for x in a))
    print(line, flush=True)
    global _logfile
    if _logfile is None:
        os.makedirs(LOG_DIR, exist_ok=True)
        _logfile = open(os.path.join(LOG_DIR, 'muse.log'), 'a', encoding='utf-8')
    _logfile.write(line + '\n')
    _logfile.flush()


_shot_no = [0]


def reset_artifacts():
    """每轮清掉上一轮的截图和日志，仓库里只保留本次运行的证据"""
    try:
        os.makedirs(SHOT_DIR, exist_ok=True)
        for f in os.listdir(SHOT_DIR):
            if f.lower().endswith(('.png', '.jpg')):
                os.remove(os.path.join(SHOT_DIR, f))
    except Exception:
        pass
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        p = os.path.join(LOG_DIR, 'muse.log')
        if os.path.exists(p):
            os.remove(p)
    except Exception:
        pass


def shot(tab, name):
    try:
        os.makedirs(SHOT_DIR, exist_ok=True)
        _shot_no[0] += 1
        fp = os.path.join(SHOT_DIR, '%02d-%s.png' % (_shot_no[0], name))
        # 页面导航瞬间截图会拿到 0 字节空白图，重试两次
        for _a in range(3):
            try:
                tab.get_screenshot(path=fp)
            except Exception:
                pass
            if os.path.exists(fp) and os.path.getsize(fp) > 2000:
                break
            time.sleep(1.6)
        if not os.path.exists(fp) or os.path.getsize(fp) < 2000:
            log('    [截图无效]', fp)
            try:
                os.remove(fp)
            except Exception:
                pass
            return
        log('    [截图]', fp)
    except Exception as e:
        log('    [截图失败]', name, type(e).__name__)


# ============================ 邮箱 ============================
def _dec(s):
    if not s:
        return ''
    out = ''
    for txt, enc in decode_header(s):
        out += txt.decode(enc or 'utf-8', 'ignore') if isinstance(txt, bytes) else txt
    return out


def _body(msg):
    if msg.is_multipart():
        chunks = []
        for part in msg.walk():
            if part.get_content_type() in ('text/plain', 'text/html'):
                try:
                    chunks.append(part.get_payload(decode=True).decode(
                        part.get_content_charset() or 'utf-8', 'ignore'))
                except Exception:
                    pass
        return '\n'.join(chunks)
    try:
        return msg.get_payload(decode=True).decode(msg.get_content_charset() or 'utf-8', 'ignore')
    except Exception:
        return ''


class Mail:
    """163 收码：必须上报客户端 ID，否则 SELECT 报 Unsafe Login"""

    def connect(self, tries=3):
        """163 会因频率过高直接断连，这里带重试"""
        last = None
        for i in range(tries):
            try:
                imaplib.Commands['ID'] = ('NONAUTH', 'AUTH', 'SELECTED')
                m = imaplib.IMAP4_SSL(MAIL_HOST, 993)
                m.login(MAIL_USER, MAIL_PASS)
                args = ('name', 'muse-reg', 'version', '1.0.0', 'vendor', 'gh', 'contact', MAIL_USER)
                m._simple_command('ID', '("' + '" "'.join(args) + '")')
                return m
            except Exception as e:
                last = e
                log('  IMAP 连接失败(第%d次): %s' % (i + 1, type(e).__name__))
                time.sleep(3 + i * 2)
        raise last

    def base_seq(self):
        m = self.connect()
        try:
            m.select('INBOX', readonly=True)
            _, d = m.search(None, 'ALL')
            return len(d[0].split())
        finally:
            try:
                m.logout()
            except Exception:
                pass

    def wait_code(self, addr, base, secs):
        """轮询新邮件；断连自动重连，已处理的序号不会重复读"""
        local = addr.split('@')[0].lower()
        seen, code = set(), None
        m, reconnects = None, 0
        t0, next_poll = time.time(), 0
        try:
            while time.time() - t0 < secs:
                if m is None:
                    try:
                        m = self.connect(2)
                        m.select('INBOX', readonly=True)
                    except Exception:
                        m = None
                        time.sleep(4)
                        continue
                if time.time() < next_poll:
                    time.sleep(1)
                    continue
                next_poll = time.time() + 5
                try:
                    _, d = m.search(None, 'ALL')
                    seqs = d[0].split()
                    for s in seqs[base:]:
                        k = s.decode()
                        if k in seen:
                            continue
                        seen.add(k)
                        try:
                            _, md = m.fetch(s, '(RFC822)')
                            msg = email.message_from_bytes(md[0][1])
                            to = _dec(msg.get('To')).lower()
                            if local not in to:
                                continue
                            plain = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', _body(msg)))
                            codes = re.findall(r'\b(\d{6})\b', plain)
                            log('  邮件到达 |', _dec(msg.get('Subject'))[:46], '|', codes[:1])
                            if codes:
                                return codes[-1]
                        except Exception:
                            continue
                except Exception as e:
                    reconnects += 1
                    log('  IMAP 中断(%s)，第%d次重连' % (type(e).__name__, reconnects))
                    try:
                        m.logout()
                    except Exception:
                        pass
                    m = None
                    if reconnects > 8:
                        log('  重连次数过多，放弃')
                        break
                    time.sleep(3)
        finally:
            try:
                if m:
                    m.logout()
            except Exception:
                pass
        return code


# ============================ 拟人动作 ============================
class Human:
    def __init__(self, tab):
        self.t = tab
        self.pos = (random.randint(180, 700), random.randint(180, 520))

    def _cubic(self, x0, y0, x1, y1, steps=14):
        cx1 = x0 + (x1 - x0) * random.uniform(0.2, 0.4) + random.uniform(-60, 60)
        cy1 = y0 + (y1 - y0) * random.uniform(0.2, 0.4) + random.uniform(-45, 45)
        cx2 = x0 + (x1 - x0) * random.uniform(0.6, 0.8) + random.uniform(-60, 60)
        cy2 = y0 + (y1 - y0) * random.uniform(0.6, 0.8) + random.uniform(-45, 45)
        pts = []
        for i in range(1, steps + 1):
            s = i / steps
            u = 1 - s
            pts.append((round(u ** 3 * x0 + 3 * u * u * s * cx1 + 3 * u * s * s * cx2 + s ** 3 * x1),
                        round(u ** 3 * y0 + 3 * u * u * s * cy1 + 3 * u * s * s * cy2 + s ** 3 * y1)))
        return pts

    def move(self, x, y, steps=14):
        for px, py in self._cubic(self.pos[0], self.pos[1], x, y, steps):
            self.t.run_cdp('Input.dispatchMouseEvent', type='mouseMoved', x=px, y=py, buttons=0)
            time.sleep(random.uniform(0.012, 0.03))
        self.pos = (x, y)

    def click_xy(self, x, y):
        self.move(x, y)
        time.sleep(random.uniform(0.08, 0.22))
        self.t.run_cdp('Input.dispatchMouseEvent', type='mousePressed', x=x, y=y,
                       button='left', clickCount=1, buttons=1)
        time.sleep(random.uniform(0.07, 0.16))
        self.t.run_cdp('Input.dispatchMouseEvent', type='mouseReleased', x=x, y=y,
                       button='left', clickCount=1, buttons=0)

    def click_ele(self, ele):
        try:
            x, y = ele.rect.midpoint
            self.click_xy(int(x), int(y))
            return True
        except Exception:
            try:
                ele.click()
                return True
            except Exception:
                return False

    def type(self, text, fast=False):
        for ch in text:
            self.t.run_cdp('Input.insertText', text=ch)
            time.sleep(random.uniform(0.045, 0.10) if fast else random.uniform(0.06, 0.15))
            if not fast and random.random() < 0.07:
                time.sleep(random.uniform(0.18, 0.42))
        time.sleep(random.uniform(0.4, 0.8))


# ============================ 页面工具 ============================
def muse_frame(tab):
    """direct 模式主文档就是 muse；proxy 模式在 iframe 里"""
    if ENTRY == 'direct':
        return tab
    try:
        for f in tab.get_frames():
            try:
                if 'muse.ai' in (f.url or ''):
                    return f
            except Exception:
                pass
    except Exception:
        pass
    return None


def fbody(f):
    try:
        return (f.ele('tag:body').text or '').replace('\n', ' | ')
    except Exception:
        return ''


def cont_state(f):
    try:
        return f.run_js("const b=[...document.querySelectorAll('button')]"
                        ".find(e=>(e.innerText||'').trim()==='Continue');"
                        "return b? (b.disabled?'disabled':'enabled') : 'none';")
    except Exception:
        return 'err'


def dark_modal(f):
    try:
        return bool(f.run_js("return [...document.querySelectorAll('button')]"
                             ".some(e=>(e.innerText||'').trim()==='OK')"))
    except Exception:
        return False


def age_blocked(body):
    """Meta 风控：Confirm your age 页面，只能人工上传证件/绑卡/关联 IG-FB，脚本无解"""
    b = (body or '').lower()
    return ('confirm your age' in b
            or 'choose a secure way to confirm your age' in b)


def find_any(f, selectors, timeout=1.2):
    """按候选 selector 逐个试，返回第一个命中的元素"""
    for sel in selectors:
        try:
            e = f.ele(sel, timeout=timeout)
            if e:
                return e
        except Exception:
            continue
    return None


def find_input(tab, secs=50):
    t0 = time.time()
    while time.time() - t0 < secs:
        f = muse_frame(tab)
        if f:
            e = find_any(f, EMAIL_SELECTORS, 1.2)
            if e:
                return f, e
        time.sleep(1.5)
    return None, None


def diag(tab, f, tag=''):
    """把现场信息打全，方便看日志定位"""
    try:
        log('  [%s] URL=%s' % (tag, (tab.url or '')[:110]))
    except Exception:
        pass
    try:
        log('  [%s] TITLE=%s' % (tag, (tab.title or '')[:70]))
    except Exception:
        pass
    if not f:
        log('  [%s] 没有可用 frame' % tag)
        return
    try:
        n = f.run_js("return document.querySelectorAll('input').length")
        log('  [%s] input 数量=%s' % (tag, n))
    except Exception:
        pass
    try:
        btns = f.run_js("return [...document.querySelectorAll('button,a')]"
                        ".map(e=>(e.innerText||'').trim()).filter(x=>x&&x.length<26).slice(0,12)")
        log('  [%s] 按钮=%s' % (tag, btns))
    except Exception:
        pass
    log('  [%s] BODY=%s' % (tag, fbody(f)[:260]))


def hide_overlay(f):
    try:
        f.run_js("""[...document.querySelectorAll('button,div,a,span')].forEach(e=>{
            const x=(e.innerText||'').trim();
            if(x.startsWith('Learn more')) e.style.setProperty('display','none','important');
        }); return 1;""")
    except Exception:
        pass


def solve_captcha(tab, hm):
    """proxy 模式下 shifter 的 cap-widget；direct 模式没有，直接返回"""
    if ENTRY != 'proxy':
        return True
    for _ in range(3):
        try:
            r = tab.run_js("""const w=document.querySelector('cap-widget'); if(!w||!w.shadowRoot) return null;
                const c=w.shadowRoot.querySelector('.checkbox'); if(!c) return null;
                const b=c.getBoundingClientRect();
                return JSON.stringify({x:Math.round(b.x+b.width/2),y:Math.round(b.y+b.height/2)});""")
        except Exception:
            r = None
        if not r:
            return bool(muse_frame(tab))
        d = json.loads(r)
        log('  验证码坐标', d)
        hm.click_xy(d['x'], d['y'])
        for _ in range(18):
            time.sleep(1.5)
            if muse_frame(tab):
                log('  验证码通过')
                return True
    return bool(muse_frame(tab))


# ==================== 代理专用：加载 / 白屏 / 后退 ====================
def inner_frame(tab):
    """代理里当前的内层 frame。OIDC 阶段 url 会变成 auth.meta.com，
    这时 muse_frame() 抓不到，必须放宽到"非 shifter 且有内容"的 frame。"""
    try:
        frames = list(tab.get_frames())
    except Exception:
        return None
    best, best_len = None, 0
    for f in frames:
        try:
            u = f.url or ''
            if 'shifter.io' in u or u in ('about:blank', ''):
                continue
            if 'muse.ai' in u or 'auth.meta.com' in u or 'facebook.com' in u:
                return f
            b = fbody(f)
            if len(b) > best_len:
                best, best_len = f, len(b)
        except Exception:
            pass
    return best


def proxy_body(tab):
    """代理外层页面的正文，用来判断是不是还卡在 shifter 的连接页"""
    try:
        return (tab.ele('tag:body').text or '').replace('\n', ' | ')
    except Exception:
        return ''


def proxy_dismiss(tab, hm=None):
    """关掉 shifter 可能弹出的 cookie / 提示条，避免挡住 iframe"""
    try:
        r = tab.run_js("""
        const re=/^(accept|accept all|agree|ok|got it|allow|同意|接受|我知道了)$/i;
        let n=0;
        document.querySelectorAll('button,[role="button"],a').forEach(function(e){
          const t=(e.innerText||'').trim();
          const b=e.getBoundingClientRect();
          if(re.test(t) && b.width>10 && b.height>10 && b.width<260){ e.click(); n++; }
        });
        return n;""")
        if r:
            log('  关闭代理提示 %d 个' % r)
            time.sleep(1.2)
        return r
    except Exception:
        return 0


def proxy_back(tab, hm=None):
    """点代理页面自带的「后退」按钮 —— iframe 的历史不在浏览器 history 里"""
    try:
        r = tab.run_js("""
        const cands=[...document.querySelectorAll('button,[role="button"],a,div')];
        for (const e of cands){
          const l=((e.getAttribute('aria-label')||'')+' '+(e.getAttribute('title')||'')).trim();
          if(!l) continue;
          if(!/后退|返回|back|previous|reload|重新加载/i.test(l)) continue;
          const b=e.getBoundingClientRect();
          if(b.width<8||b.height<8) continue;
          if(/reload|重新加载/i.test(l)) continue;
          e.click();
          return Math.round(b.x+b.width/2)+','+Math.round(b.y+b.height/2);
        }
        return 'none';""")
        log('  代理后退按钮:', r)
        return r
    except Exception as e:
        log('  代理后退异常', type(e).__name__)
        return 'none'


def proxy_wait(tab, secs=90, tries=3):
    """等 shifter 把 muse 装进 iframe 且可操作；白屏/超时就 reload 重来"""
    for attempt in range(1, tries + 1):
        t0, last = time.time(), ''
        while time.time() - t0 < secs:
            f = muse_frame(tab)
            if f:
                if find_any(f, EMAIL_SELECTORS, 1.0):
                    log('  代理就绪（%ds）' % int(time.time() - t0))
                    return f
                b = fbody(f)
                if b and 'Shifter' not in b and '正在通过' not in b:
                    return f
            else:
                # 每 20 秒尝试关一次代理的遮挡提示
                if int(time.time() - t0) % 20 < 2:
                    proxy_dismiss(tab)
            last = proxy_body(tab)[:90]
            time.sleep(2)
        log('  代理第%d次未就绪（%.0fs）页面: %s' % (attempt, time.time() - t0, last))
        shot(tab, 'proxy-retry-%d' % attempt)
        if attempt < tries:
            try:
                tab.refresh()
                log('  已刷新代理页，重试')
            except Exception:
                pass
            time.sleep(7)
            try:
                solve_captcha(tab, Human(tab))
            except Exception:
                pass
    return muse_frame(tab)


def wait_ready(tab, secs=75):
    """等 muse 页面可操作（代理模式下 muse 在 iframe 里，等它出现再点入口）"""
    t0 = time.time()
    clicked = set()
    texts = ('Log in', 'Login', 'Sign in', 'Log In', 'Get started',
             'Continue with email', 'Sign up', 'Create new account', 'Continue')
    while time.time() - t0 < secs:
        f = muse_frame(tab)
        if f:
            if find_any(f, EMAIL_SELECTORS, 1.0):
                return f
            for txt in texts:
                if txt in clicked:
                    continue
                try:
                    r = f.run_js(
                        "const a=[...document.querySelectorAll('button,a,[role=\"button\"]')]"
                        ".find(e=>(e.innerText||'').trim()===%s);"
                        "if(a){a.click(); return 1;} return 0;" % json.dumps(txt))
                    if r == 1:
                        log('  点击入口:', txt)
                        clicked.add(txt)
                        time.sleep(3)
                        break
                except Exception:
                    pass
        time.sleep(2)
    return muse_frame(tab)


def fill_email(tab, hm, addr, tries=4):
    for i in range(tries):
        f, inp = find_input(tab, 40)
        if not inp:
            log('  第%d次 未找到输入框' % (i + 1))
            continue
        try:
            hm.click_ele(inp)
            time.sleep(random.uniform(0.3, 0.6))
            old = inp.run_js('return this.value') or ''
            if old:
                for _ in range(len(old) + 2):
                    tab.run_cdp('Input.dispatchKeyEvent', type='rawKeyDown', key='Backspace',
                                code='Backspace', windowsVirtualKeyCode=8, nativeVirtualKeyCode=8)
                    tab.run_cdp('Input.dispatchKeyEvent', type='keyUp', key='Backspace',
                                code='Backspace', windowsVirtualKeyCode=8, nativeVirtualKeyCode=8)
                    time.sleep(0.04)
                time.sleep(0.3)
            hm.type(addr)
            val = inp.run_js('return this.value')
            st = cont_state(f)
            log('  第%d次 值=%r Continue=%s' % (i + 1, val, st))
            if val == addr and st == 'enabled':
                return f, True
        except Exception as e:
            log('  第%d次 异常 %s' % (i + 1, type(e).__name__))
        time.sleep(random.uniform(1.5, 2.5))
    return None, False


def pick(f, hm, label, value):
    """点开生日下拉并选值，兼容原生 select / 自定义 listbox，找不到就滚动再试"""
    ele = None
    for sel in ('css:button[aria-label="%s"]' % label,
                'css:div[role="button"][aria-label="%s"]' % label,
                'css:select[aria-label="%s"]' % label):
        try:
            ele = f.ele(sel, timeout=2)
            if ele:
                break
        except Exception:
            continue
    if not ele:
        log('    %s 下拉未找到' % label)
        return 'nobtn'

    try:
        tag = ele.run_js('return this.tagName')
    except Exception:
        tag = ''

    if tag == 'SELECT':
        try:
            r = ele.run_js("const v=%s; const o=[...this.options].find(x=>x.textContent.trim()===v);"
                           "if(!o) return 'no'; this.value=o.value;"
                           "this.dispatchEvent(new Event('change',{bubbles:true})); return 'ok';"
                           % json.dumps(value))
        except Exception:
            r = 'err'
        log('    %s -> %s (select)' % (label, r))
        return r

    hm.click_ele(ele)
    time.sleep(random.uniform(0.7, 1.0))
    try:
        n = f.run_js("return document.querySelectorAll('[role=\"option\"]').length")
        log('    %s 展开 option 数=%s' % (label, n))
    except Exception:
        pass

    r = 'no'
    for _ in range(4):
        try:
            r = f.run_js("const v=%s;"
                         "const ops=[...document.querySelectorAll('[role=\"option\"],[role=\"menuitem\"]')];"
                         "const op=ops.find(e=>(e.innerText||'').trim()===v);"
                         "if(!op) return 'no'; op.click(); return 'ok';" % json.dumps(value))
        except Exception:
            r = 'err'
        if r == 'ok':
            break
        try:
            f.run_js("const box=[...document.querySelectorAll('[role=\"listbox\"],[role=\"menu\"]')].pop();"
                     "if(box) box.scrollTop += 320; return 1;")
        except Exception:
            pass
        time.sleep(0.6)
    time.sleep(random.uniform(0.4, 0.7))
    log('    %s -> %s' % (label, r))
    return r


def fill_birthday(f, hm):
    """新版流程的生日页：只填 Month/Day/Year + Confirm，没有姓名"""
    pick(f, hm, 'Month', BIRTH[0])
    pick(f, hm, 'Day', BIRTH[1])
    pick(f, hm, 'Year', BIRTH[2])
    got = None
    try:
        got = f.run_js("return ['Month','Day','Year'].map(function(L){"
                       "const b=document.querySelector('button[aria-label=\"'+L+'\"]');"
                       "return b? b.innerText.replace(/\\n/g,' ').trim() : '?';})")
        log('    生日回读:', got)
    except Exception:
        pass
    return got


def fill_name(f, hm):
    """旧版流程的姓名页（Finish creating）"""
    for label, txt in (('First name', FIRST), ('Last name', LAST)):
        try:
            e = f.ele('css:input[aria-label="%s"]' % label, timeout=6)
        except Exception:
            e = None
        if not e:
            log('    缺 %s 输入框' % label)
            continue
        hm.click_ele(e)
        time.sleep(random.uniform(0.25, 0.5))
        hm.type(txt, fast=True)
    try:
        log('    姓名回读:', f.run_js(
            "return [...document.querySelectorAll('input[aria-label$=\"name\"]')].map(function(e){return e.value})"))
    except Exception:
        pass


# ==================== 登录成功后：填邀请码 + 英语对话 ====================
# 邀请码：点左下角「两个横杠」→ Settings → 邀请码按钮 → 填入 → Confirm
INVITE_CODE = (os.environ.get('INVITE_CODE') or '67JS41').strip()
CHAT_LINES = [
    'Hey Muse! I just finished setting up. What can you help me with today?',
    'Nice. Could you help me plan my morning tomorrow?',
    'Perfect, thanks a lot. Talk to you later!',
]


def dump_ui(f, tag, limit=40):
    """把可见按钮/输入框全打进日志，定位不到元素时靠它排查"""
    if not f:
        log('    [UI:%s] 没有 frame' % tag)
        return []
    try:
        rows = f.run_js("""
        const out=[];
        document.querySelectorAll('button,[role="button"],a,input,textarea,[contenteditable="true"]').forEach(function(e){
          const b=e.getBoundingClientRect();
          if(b.width<6||b.height<6) return;
          if(b.top<-5||b.left<-5||b.top>innerHeight||b.left>innerWidth) return;
          const t=(e.innerText||'').trim().replace(/\\s+/g,' ').slice(0,32);
          const l=(e.getAttribute('aria-label')||e.getAttribute('title')||e.getAttribute('placeholder')||'').trim().slice(0,32);
          out.push(e.tagName+'|'+t+'|'+l+'|'+Math.round(b.x)+','+Math.round(b.y)+','+Math.round(b.width)+','+Math.round(b.height));
        });
        return out;
        """)
    except Exception as e:
        log('    [UI:%s] 读取失败 %s' % (tag, type(e).__name__))
        return []
    rows = rows or []
    log('    [UI:%s] 可见元素 %d 个' % (tag, len(rows)))
    for r in rows[:limit]:
        log('      ', r)
    return rows


def _hit(tab, hm, pattern, tags='button,[role="button"],a,li,div,span,p,label', y0=0.0, y1=1.0, dry=False):
    """按文字/aria-label 匹配元素，取最内层那个，真实鼠标点它中心
    y0/y1 是纵向范围（按视口高度比例），用来排除设置面板之外的同名按钮"""
    f = muse_frame(tab)
    if not f:
        return None
    js = """
    const re = new RegExp(%s, 'i');
    const vh = innerHeight;
    const cands = [];
    document.querySelectorAll(%s).forEach(function(e){
      const b = e.getBoundingClientRect();
      if (b.width < 8 || b.height < 8) return;
      if (b.top < 0 || b.left < 0 || b.top > innerHeight || b.left > innerWidth) return;
      if (b.top < vh * %s || b.top > vh * %s) return;
      const t = (e.innerText || '').trim().replace(/\\s+/g, ' ');
      const l = ((e.getAttribute('aria-label')||'') + ' ' + (e.getAttribute('title')||'')).trim();
      if (!(re.test(t) || re.test(l))) return;
      if (t.length > 60) return;
      cands.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                  a: Math.round(b.width*b.height), t: t.slice(0,34), l: l.slice(0,34)});
    });
    if (!cands.length) return 'none';
    cands.sort(function(p, q){ return p.a - q.a; });
    return JSON.stringify(cands[0]);
    """ % (json.dumps(pattern), json.dumps(tags), y0, y1)
    try:
        r = f.run_js(js)
    except Exception as e:
        log('    匹配异常 %s' % type(e).__name__)
        return None
    if not r or r == 'none':
        return None
    try:
        d = json.loads(r)
    except Exception:
        return None
    log('    命中 %r %r @%s,%s' % (d['t'], d['l'], d['x'], d['y']))
    if not dry:
        hm.click_xy(d['x'], d['y'])
    return d


def _esc(tab, times=2):
    for _ in range(times):
        tab.run_cdp('Input.dispatchKeyEvent', type='rawKeyDown', key='Escape', code='Escape',
                    windowsVirtualKeyCode=27, nativeVirtualKeyCode=27)
        tab.run_cdp('Input.dispatchKeyEvent', type='keyUp', key='Escape', code='Escape',
                    windowsVirtualKeyCode=27, nativeVirtualKeyCode=27)
        time.sleep(0.4)


def press_enter(tab):
    """真实回车：rawKeyDown + char + keyUp（muse 只认这套）"""
    tab.run_cdp('Input.dispatchKeyEvent', type='rawKeyDown', key='Enter', code='Enter',
                windowsVirtualKeyCode=13, nativeVirtualKeyCode=13)
    time.sleep(random.uniform(0.05, 0.12))
    tab.run_cdp('Input.dispatchKeyEvent', type='char', text='\r', key='Enter', code='Enter',
                windowsVirtualKeyCode=13)
    time.sleep(random.uniform(0.04, 0.10))
    tab.run_cdp('Input.dispatchKeyEvent', type='keyUp', key='Enter', code='Enter',
                windowsVirtualKeyCode=13, nativeVirtualKeyCode=13)


def clear_field(tab):
    """Ctrl+A 再 Delete，清掉输入框里可能残留的内容"""
    tab.run_cdp('Input.dispatchKeyEvent', type='rawKeyDown', key='a', code='KeyA',
                modifiers=2, windowsVirtualKeyCode=65, nativeVirtualKeyCode=65)
    tab.run_cdp('Input.dispatchKeyEvent', type='keyUp', key='a', code='KeyA',
                modifiers=2, windowsVirtualKeyCode=65, nativeVirtualKeyCode=65)
    time.sleep(0.3)
    tab.run_cdp('Input.dispatchKeyEvent', type='rawKeyDown', key='Delete', code='Delete',
                windowsVirtualKeyCode=46, nativeVirtualKeyCode=46)
    tab.run_cdp('Input.dispatchKeyEvent', type='keyUp', key='Delete', code='Delete',
                windowsVirtualKeyCode=46, nativeVirtualKeyCode=46)
    time.sleep(0.3)


def open_side_menu(tab, hm):
    """点左下角的「两个横杠」：限定左侧栏 + 视口下半部，取最靠下的那个"""
    f = muse_frame(tab)
    if not f:
        return False
    for sel in ('button,[role="button"],a', 'div,span'):
        js = """
        const vw = innerWidth, vh = innerHeight;
        const cands = [];
        document.querySelectorAll(%s).forEach(function(e){
          const b = e.getBoundingClientRect();
          if (b.width < 10 || b.height < 10 || b.width > 90 || b.height > 90) return;
          if (b.left > vw * 0.16) return;
          if (b.top < vh * 0.5) return;
          cands.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                      top: Math.round(b.top),
                      l: (e.getAttribute('aria-label')||'').slice(0,26),
                      t: (e.innerText||'').trim().slice(0,20)});
        });
        if (!cands.length) return 'none';
        cands.sort(function(p, q){ return q.top - p.top; });
        return JSON.stringify(cands.slice(0, 3));
        """ % json.dumps(sel)
        try:
            r = f.run_js(js)
        except Exception:
            r = 'none'
        log('    左下候选(%s): %s' % (sel[:14], r))
        if r and r != 'none':
            try:
                cands = json.loads(r)
            except Exception:
                continue
            if cands:
                p = cands[0]
                hm.click_xy(p['x'], p['y'])
                log('    已点左下角按钮 @%s,%s (%s)' % (p['x'], p['y'], p.get('l') or p.get('t')))
                return True
    return False


def click_settings_item(tab, hm):
    """≡ 弹出菜单后，精确点「Settings」那一项。
    菜单项从上到下是 Keyboard shortcuts / Download apps / Report an issue / Settings，
    所以取纵向最靠下的那个文字节点。"""
    f = muse_frame(tab)
    if not f:
        return False
    try:
        r = f.run_js("""
        const vh = innerHeight;
        const cs = [];
        document.querySelectorAll('button,[role="button"],a,li,div,span').forEach(function(e){
          const t = (e.innerText || '').trim();
          if (t !== 'Settings' && t !== 'Preferences') return;
          const b = e.getBoundingClientRect();
          if (b.width < 20 || b.height < 12 || b.width > 320 || b.height > 74) return;
          if (b.top < vh * 0.35) return;
          cs.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                   top: Math.round(b.top), h: Math.round(b.height)});
        });
        if (!cs.length) return 'none';
        cs.sort(function(p, q){ return q.top - p.top; });
        return JSON.stringify(cs[0]);
        """)
    except Exception:
        r = 'none'
    log('    Settings 菜单项: %s' % r)
    if not r or r == 'none':
        return False
    try:
        p = json.loads(r)
    except Exception:
        return False
    hm.click_xy(p['x'], p['y'])
    time.sleep(random.uniform(2.6, 3.6))
    return True


PAT_INVITE = 'redeem.{0,14}invite|invite code|邀请码|invitation code'


def recover_app(tab, hm):
    """应用主区可能停在 'Something went wrong / Try again'（后端 workspace 还没起来）。
    这时点左下角 Settings 只会弹出精简版（General / Help / Log out，没有邀请码入口），
    所以必须先点 Try again 把应用恢复出来。"""
    for i in range(1, 6):
        f = muse_frame(tab)
        if not f:
            time.sleep(5)
            continue
        try:
            b = fbody(f)
        except Exception:
            b = ''
        if 'Something went wrong' not in b and 'Try again' not in b:
            if i > 1:
                log('  应用已恢复（重试 %d 次后）' % (i - 1))
            return True
        log('  应用报错页，点 Try again（第%d次）' % i)
        shot(tab, 'app-error-%d' % i)
        try:
            ok = f.run_js("""
            const cs = [];
            document.querySelectorAll('button,[role="button"]').forEach(function(e){
              const t = (e.innerText || '').trim();
              if (!/^try again$/i.test(t)) return;
              const b = e.getBoundingClientRect();
              if (b.width < 40 || b.height < 18) return;
              if (b.top < 0 || b.top > innerHeight) return;
              cs.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                       a: Math.round(b.width*b.height)});
            });
            if (!cs.length) return 'none';
            cs.sort(function(p, q){ return q.a - p.a; });
            return JSON.stringify(cs[0]);
            """)
        except Exception:
            ok = 'none'
        log('    Try again 按钮: %s' % ok)
        if not ok or ok == 'none':
            return False
        try:
            p = json.loads(ok)
        except Exception:
            return False
        hm.click_xy(p['x'], p['y'])
        time.sleep(random.uniform(12, 16))
        shot(tab, 'app-retry-%d' % i)
    f = muse_frame(tab)
    try:
        b = fbody(f) if f else ''
    except Exception:
        b = ''
    return 'Something went wrong' not in b


def finish_onboarding(tab, hm):
    """首次进应用会停在激活引导：'What would you like to call me?' + Alder/Luna/Muse。
    不选完这一步，设置面板点不开、发消息也不会回复。"""
    f = muse_frame(tab)
    if not f:
        return False
    try:
        b = fbody(f)
        u = tab.url or ''
    except Exception:
        b, u = '', ''
    if not ('What would you like to call me' in b or 'personal agent' in b
            or 'activation_view=setup' in u):
        return False
    log('  检测到新手引导（选助手名），先完成')
    shot(tab, 'onboarding')
    for name in ('Muse', 'Alder', 'Luna'):
        try:
            r = f.run_js("""
            const want = %s;
            const cs = [];
            document.querySelectorAll('button,[role="button"]').forEach(function(e){
              const t = (e.innerText || '').trim();
              if (t !== want) return;
              const b = e.getBoundingClientRect();
              if (b.width < 40 || b.height < 14) return;
              cs.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                       a: Math.round(b.width*b.height)});
            });
            if (!cs.length) return 'none';
            cs.sort(function(p, q){ return p.a - q.a; });
            return JSON.stringify(cs[0]);
            """ % json.dumps(name))
        except Exception:
            r = 'none'
        log('    助手名候选 %s: %s' % (name, r))
        if r and r != 'none':
            try:
                p = json.loads(r)
            except Exception:
                continue
            hm.click_xy(p['x'], p['y'])
            log('    已选助手名 %s @%s,%s' % (name, p['x'], p['y']))
            time.sleep(random.uniform(4.0, 6.0))
            shot(tab, 'onboarding-done')
            # 有的版本选完还要点一次 Continue / Get started
            try:
                _hit(tab, hm, '^(continue|next|get started|done|ok)$', y0=0.15, y1=0.95)
            except Exception:
                pass
            time.sleep(random.uniform(3.0, 5.0))
            shot(tab, 'onboarding-after')
            log('    引导后: %s' % fbody(muse_frame(tab) or f)[:90])
            return True
    return False


def click_sidebar_settings(tab, hm):
    """精确点左侧栏底部的 Settings 按钮（实测 0,689,72,56）。
    不能用「最靠下的按钮」代替——它上面还有个 Get the Muse app。"""
    f = muse_frame(tab)
    if not f:
        return False
    try:
        r = f.run_js("""
        const vw = innerWidth, vh = innerHeight;
        const cs = [];
        document.querySelectorAll('button,[role="button"],a').forEach(function(e){
          const l = ((e.getAttribute('aria-label')||'') + ' ' + (e.getAttribute('title')||'')
                     + ' ' + (e.innerText||'')).trim().replace(/\\s+/g, ' ');
          if (!/^(settings|preferences)$/i.test(l)) return;
          const b = e.getBoundingClientRect();
          if (b.width < 20 || b.height < 16) return;
          if (b.left > vw * 0.22) return;
          cs.push({x: Math.round(b.x + b.width/2), y: Math.round(b.y + b.height/2),
                   top: Math.round(b.top), a: Math.round(b.width*b.height)});
        });
        if (!cs.length) return 'none';
        cs.sort(function(p, q){ return p.top - q.top; });
        return JSON.stringify(cs);
        """)
    except Exception:
        r = 'none'
    log('    侧边栏 Settings 候选: %s' % r)
    if not r or r == 'none':
        return False
    try:
        cs = json.loads(r)
    except Exception:
        return False
    if not cs:
        return False
    p = cs[-1]
    hm.click_xy(p['x'], p['y'])
    log('    已点侧边栏 Settings @%s,%s' % (p['x'], p['y']))
    return True


def open_settings(tab, hm):
    """反复尝试打开设置面板：优先直接点侧边栏底部 Settings，失败再退回 ≡ 菜单"""
    for attempt in range(1, 4):
        if _hit(tab, hm, PAT_INVITE, y0=0.0, y1=1.0, dry=True):
            log('  设置面板已打开')
            return True
        if click_sidebar_settings(tab, hm):
            time.sleep(random.uniform(2.4, 3.4))
            if _hit(tab, hm, PAT_INVITE, y0=0.0, y1=1.0, dry=True):
                log('  设置面板已打开（直点 Settings）')
                return True
            log('  直点 Settings 后没看到邀请码入口，退回 ≡ 菜单')
        _esc(tab, 1)
        time.sleep(0.8)
        open_side_menu(tab, hm)
        time.sleep(random.uniform(2.2, 3.0))
        shot(tab, 'side-menu-%d' % attempt)
        click_settings_item(tab, hm)
        if _hit(tab, hm, PAT_INVITE, y0=0.0, y1=1.0, dry=True):
            log('  设置面板已打开（第%d次）' % attempt)
            return True
        log('  第%d次尝试没打开设置面板' % attempt)
        time.sleep(1.5)
    return False


def enter_invite(tab, hm):
    """左下角按钮 → Settings → 邀请码 → 填入 → Confirm"""
    log('  --- 填邀请码 %s ---' % INVITE_CODE)
    if not open_settings(tab, hm):
        log('  没能打开设置面板')
        dump_ui(muse_frame(tab), 'settings-fail')
        return False
    shot(tab, 'settings')
    dump_ui(muse_frame(tab), 'settings')

    hit = _hit(tab, hm, PAT_INVITE, y0=0.0, y1=1.0)
    if not hit:
        hit = _hit(tab, hm, 'invite|referral|promo', y0=0.05, y1=0.95)
    if not hit:
        log('  设置里没有邀请码入口')
        return False
    time.sleep(random.uniform(1.5, 2.5))
    shot(tab, 'invite-panel')
    dump_ui(muse_frame(tab), 'invite-panel')

    f = muse_frame(tab)
    inp = None
    try:
        r = f.run_js("""
        const vh = innerHeight;
        const cands = [];
        document.querySelectorAll('input[type="text"],input:not([type]),textarea,[contenteditable="true"]').forEach(function(e){
          const b = e.getBoundingClientRect();
          if (b.width < 60 || b.height < 16) return;
          if (b.top < 0 || b.left < 0 || b.top > innerHeight || b.left > innerWidth) return;
          if (b.top < vh * 0.08) return;
          const ph = ((e.getAttribute('placeholder')||'') + ' ' + (e.getAttribute('aria-label')||'')).toLowerCase();
          if (ph.indexOf('message') >= 0) return;   // 排除底部聊天输入框
          cands.push({x: Math.round(b.x+b.width/2), y: Math.round(b.y+b.height/2),
                      a: Math.round(b.width*b.height), ph: ph.trim().slice(0,26)});
        });
        if (!cands.length) return 'none';
        cands.sort(function(p, q){ return q.a - p.a; });
        return JSON.stringify(cands[0]);
        """)
        log('    邀请码输入框:', r)
        if r and r != 'none':
            inp = json.loads(r)
    except Exception as e:
        log('    找输入框异常 %s' % type(e).__name__)

    if not inp:
        log('  没找到邀请码输入框')
        return False

    hm.click_xy(inp['x'], inp['y'])
    time.sleep(random.uniform(0.4, 0.7))
    clear_field(tab)
    hm.type(INVITE_CODE, fast=True)
    try:
        log('    框内值:', repr(f.run_js("return document.activeElement?document.activeElement.value:''")))
    except Exception:
        pass
    time.sleep(random.uniform(0.4, 0.8))
    shot(tab, 'invite-filled')

    # 确认按钮：只认真正的按钮元素，且文字整词匹配，避免点到弹窗标题
    if not _hit(tab, hm, '^(confirm|redeem( code)?|apply|submit|save|done|确认|激活)$',
                tags='button,[role="button"]', y0=0.06, y1=0.92):
        log('  没有确认按钮，改按回车')
        press_enter(tab)
    time.sleep(random.uniform(2.5, 4.0))
    shot(tab, 'invite-done')
    dump_ui(muse_frame(tab), 'invite-done')
    _esc(tab, 2)
    time.sleep(1.0)
    return True


def chat_box(f):
    """找底部消息输入框：优先 placeholder 含 message 的、面积最大的"""
    if not f:
        return None
    try:
        r = f.run_js("""
        const cands=[];
        document.querySelectorAll('textarea,input[type="text"],[contenteditable="true"]').forEach(function(e){
          const b=e.getBoundingClientRect();
          if(b.width<150||b.height<18) return;
          if(b.top < innerHeight*0.45) return;
          if(b.top<0||b.left<0||b.left>innerWidth) return;
          const ph=((e.getAttribute('placeholder')||'')+' '+(e.getAttribute('aria-label')||'')).toLowerCase();
          let score=b.width*b.height;
          if(ph.indexOf('message')>=0) score*=3;
          cands.push({x:Math.round(b.x+b.width/2),y:Math.round(b.y+b.height/2),
                      score:score, ph:ph.trim().slice(0,28)});
        });
        if(!cands.length) return 'none';
        cands.sort(function(p,q){return q.score-p.score;});
        return JSON.stringify(cands[0]);
        """)
    except Exception:
        return None
    if not r or r == 'none':
        return None
    try:
        return json.loads(r)
    except Exception:
        return None


def chat_with_muse(tab, hm):
    """用英语跟 Muse 聊三轮，每轮等它回完再发下一句"""
    log('  --- 英语对话 ---')
    sent = 0
    for i, line in enumerate(CHAT_LINES, 1):
        time.sleep(random.uniform(1.5, 2.5))
        f = muse_frame(tab)
        box = chat_box(f)
        if not box:
            log('  第%d轮 没找到消息框' % i)
            shot(tab, 'chat-nobox')
            dump_ui(f, 'chat-nobox')
            break
        hm.click_xy(box['x'], box['y'])
        time.sleep(random.uniform(0.4, 0.8))
        clear_field(tab)          # 先清掉可能有残留的内容
        before = fbody(f)
        hm.type(line, fast=False)
        time.sleep(random.uniform(0.5, 1.0))
        shot(tab, 'chat-%d-typed' % i)
        press_enter(tab)
        sent += 1
        log('  第%d轮 已发送: %s' % (i, line))
        # 等它真正回完：Stop 按钮消失 且 文本明显变长
        for _ in range(12):
            time.sleep(5)
            f = muse_frame(tab) or f
            busy = False
            try:
                busy = bool(f.run_js("return [...document.querySelectorAll('button')]"
                                     ".some(function(e){return (e.getAttribute('aria-label')||'').trim()==='Stop';})"))
            except Exception:
                busy = False
            b = fbody(f)
            if not busy and len(b) > len(before) + 40:
                break
        shot(tab, 'chat-%d-reply' % i)
        log('  第%d轮 正文 %d -> %d 字' % (i, len(before), len(fbody(f))))
        log('  第%d轮 尾部: %s' % (i, re.sub(r'\s+', ' ', fbody(f))[-120:]))
    log('  对话完成，共发送 %d 条' % sent)


def warm_up(tab, hm):
    """Muse 要点第一句话才开始初始化（Warming up）。
    初始化期间点设置、点输入框都没反应，所以先热一句把后台跑起来。"""
    f = muse_frame(tab)
    box = chat_box(f)
    if not box:
        log('  热身：没找到消息框，跳过')
        return False
    log('  热身：先发一句唤醒 Muse')
    hm.click_xy(box['x'], box['y'])
    time.sleep(random.uniform(0.5, 0.9))
    clear_field(tab)
    hm.type('Hey Muse, just getting set up here.', fast=False)
    time.sleep(0.6)
    press_enter(tab)
    t0 = time.time()
    while time.time() - t0 < 200:
        time.sleep(6)
        b = fbody(muse_frame(tab) or f)
        if 'Warming up' not in b:
            log('  热身完成（%.0fs）' % (time.time() - t0))
            shot(tab, 'warmed')
            return True
        if int(time.time() - t0) % 30 < 7:
            log('    仍在 Warming up（%.0fs）' % (time.time() - t0))
    log('  热身超时（200s），继续尝试')
    return False


def post_login(tab, hm):
    """进应用后的收尾：填邀请码 + 聊几句"""
    log('  ===== 登录后处理：邀请码 / 英语对话 =====')
    time.sleep(random.uniform(4, 6))
    f = muse_frame(tab)
    if not f:
        log('  登录后拿不到 frame，跳过收尾')
        return
    shot(tab, 'app-loaded')
    dump_ui(f, 'app-loaded')

    # 应用可能停在「Something went wrong / Try again」，先恢复
    try:
        recover_app(tab, hm)
    except Exception as e:
        log('  恢复应用异常 %s %s' % (type(e).__name__, e))
    # 首次进应用会停在「What would you like to call me?」，必须先走完引导，
    # 否则热身消息、设置面板、聊天输入全都会被忽略
    try:
        finish_onboarding(tab, hm)
    except Exception as e:
        log('  引导流程异常 %s %s' % (type(e).__name__, e))
    # 再把 Muse 唤醒（首次交互才触发初始化），否则设置面板点不开
    try:
        warm_up(tab, hm)
    except Exception as e:
        log('  热身异常 %s %s' % (type(e).__name__, e))
    try:
        enter_invite(tab, hm)
    except Exception as e:
        log('  邀请码流程异常 %s %s' % (type(e).__name__, e))
        shot(tab, 'invite-err')
    try:
        _esc(tab, 1)
        time.sleep(1.2)
        chat_with_muse(tab, hm)
    except Exception as e:
        log('  对话流程异常 %s %s' % (type(e).__name__, e))
        shot(tab, 'chat-err')
    shot(tab, 'final-app')


# ============================ 主流程 ============================
def main():
    reset_artifacts()
    if not TARGET_EMAIL:
        log('缺少 TARGET_EMAIL，退出'); return 2
    if not MAIL_USER or not MAIL_PASS:
        log('缺少 MAIL_USER / MAIL_PASS（GitHub Secrets），退出'); return 2

    global FIRST, LAST
    FIRST, LAST = random.choice(FIRST_POOL), random.choice(LAST_POOL)

    log('===== Muse 注册（Actions）=====')
    log('邮箱:', TARGET_EMAIL, '| 入口:', ENTRY, '| 节点:', COUNTRY if ENTRY == 'proxy' else '-')
    log('本次姓名:', FIRST, LAST, '| 生日:', BIRTH[0], BIRTH[1], BIRTH[2])

    try:
        from DrissionPage import ChromiumOptions, ChromiumPage
    except Exception as e:
        log('DrissionPage 未安装:', e); return 4

    co = ChromiumOptions().auto_port()
    co.headless(True)
    for a in ('--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu',
              '--window-size=1280,900', '--lang=en-US',
              '--disable-blink-features=AutomationControlled',
              '--disable-features=Translate'):
        co.set_argument(a)
    for pth in (r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
                r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'):
        if os.path.exists(pth):
            try:
                co.set_browser_path(pth)
                log('浏览器路径:', pth)
            except Exception:
                pass
            break
    try:
        p = ChromiumPage(co)
    except Exception as e:
        log('浏览器启动失败:', type(e).__name__, e); return 4

    if ENTRY == 'proxy':
        url = PROXY.format(c=COUNTRY)
        log('打开代理页:', url[:90])
        tab = p.new_tab(url)
        time.sleep(random.uniform(8, 11))
        shot(tab, 'open')
        hm = Human(tab)
        for _ in range(random.randint(1, 3)):
            hm.move(random.randint(150, 800), random.randint(150, 600), steps=8)
            time.sleep(random.uniform(0.2, 0.5))
        proxy_dismiss(tab, hm)
        solve_captcha(tab, hm)
        shot(tab, 'proxy-captcha')
        f = proxy_wait(tab, secs=90, tries=3)
        if not f:
            log('RESULT: NO_PAGE 代理没把 muse 加载出来（shifter 隧道超时/白屏）')
            log('  代理节点 %s；可换 COUNTRY=hk/jp/sg/us 再试' % COUNTRY)
            diag(tab, None, 'proxy-fail')
            shot(tab, 'proxy-fail')
            return 4
        log('  代理已装载 muse:', fbody(f)[:60])
        # 装进来后可能还停在 muse 营销首页，需要点 Log in / Get started
        f = wait_ready(tab, 50) or f
    else:
        tab, f = None, None
        for i, url in enumerate(ENTRY_URLS, 1):
            if tab is None:
                tab = p.new_tab(url)
            else:
                try:
                    tab.get(url)
                except Exception:
                    tab = p.new_tab(url)
            log('打开直连入口%d: %s' % (i, url))
            time.sleep(random.uniform(9, 12))
            shot(tab, 'open-%d' % i)
            hm = Human(tab)
            for _ in range(random.randint(1, 2)):
                hm.move(random.randint(150, 800), random.randint(150, 600), steps=8)
                time.sleep(random.uniform(0.2, 0.5))
            f = wait_ready(tab, 45)
            if f and find_any(f, EMAIL_SELECTORS, 1.0):
                log('  入口%d 命中输入框' % i)
                break
            log('  入口%d 没有输入框，诊断如下' % i)
            diag(tab, f, 'entry%d' % i)
            f = None
        hm = Human(tab)
    if not f:
        log('RESULT: NO_PAGE 页面没准备好')
        diag(tab, muse_frame(tab), 'fail')
        shot(tab, 'no-page')
        return 4
    hide_overlay(f)
    log('  页面:', fbody(f)[:60])
    shot(tab, 'landing')

    f, ok = fill_email(tab, hm, TARGET_EMAIL)
    if not ok:
        log('RESULT: NO_CONT Continue 未激活')
        shot(tab, 'cont-disabled')
        return 3
    shot(tab, 'email-filled')

    mail = Mail()
    try:
        base = mail.base_seq()
        log('  邮件基线 %d' % base)
    except Exception as e:
        log('  收码邮箱登录失败:', type(e).__name__, e); return 2

    try:
        btn = f.ele('xpath://button[normalize-space()="Continue"]', timeout=5)
        hm.click_ele(btn)
        log('  Continue 已点击', time.strftime('%H:%M:%S'))
    except Exception as e:
        log('  点 Continue 失败:', e); return 3

    ci = None
    for _ in range(16):
        time.sleep(2)
        f = muse_frame(tab) or f
        try:
            ci = find_any(f, CODE_SELECTORS, 0.5)
        except Exception:
            ci = None
        if ci:
            log('  验证码页就绪'); break
    if not ci:
        log('RESULT: BOUNCE 没进验证码页')
        shot(tab, 'bounced')
        return 1
    shot(tab, 'code-page')

    code = mail.wait_code(TARGET_EMAIL, base, CODE_WAIT)
    if not code and RESEND_WAIT > 0:
        log('  %ds 没收到，点 Resend' % CODE_WAIT)
        try:
            f.run_js("const a=[...document.querySelectorAll('button,a,div,span')]"
                     ".find(e=>(e.innerText||'').trim()==='Resend code'); if(a)a.click(); return 1;")
        except Exception:
            pass
        code = mail.wait_code(TARGET_EMAIL, base, RESEND_WAIT)
    if not code:
        log('RESULT: FAIL 注册失败：没有收到验证码（等待 %ds）' % CODE_WAIT)
        log('  Meta 已发送，但 %s 的邮件没进 163 收件箱' % TARGET_EMAIL)
        log('  排查：确认该 Outlook 邮箱已设置转发到 luo1764682172@163.com')
        shot(tab, 'no-code')
        return 2
    log('  验证码', code)

    try:
        hm.click_ele(ci)
    except Exception:
        f = muse_frame(tab) or f
        ci = find_any(f, CODE_SELECTORS, 6)
        hm.click_ele(ci)
    hm.type(code, fast=True)
    time.sleep(1.2)
    try:
        log('  码值', repr(ci.run_js('return this.value')))
    except Exception:
        pass

    for _ in range(16):
        time.sleep(1.2)
        if 'Enter your code' not in fbody(f):
            break
    log('  下一步:', fbody(f)[:90])
    shot(tab, 'after-code')

    def confirm(fh, tag):
        try:
            hm.click_ele(fh.ele('xpath://button[normalize-space()="Confirm"]', timeout=6))
            log('  已点 Confirm（%s）' % tag)
        except Exception as e:
            log('  Confirm 点击失败（%s）%s' % (tag, type(e).__name__))
            return
        for _ in range(14):
            time.sleep(2)
            fh = muse_frame(tab) or fh
            if dark_modal(fh):
                log('  >>> 深色弹窗'); return
            if tag == '生日' and 'birthday' not in fbody(fh).lower():
                return
            if tag == '姓名' and 'Finish creating' not in fbody(fh):
                return

    # ---- 阶段 A：生日页（新版流程：验证码后先填生日，页面上没有姓名）----
    f = muse_frame(tab) or f
    if 'birthday' in fbody(f).lower():
        log('  生日页')
        fill_birthday(f, hm)
        shot(tab, 'birthday-filled')
        confirm(f, '生日')

    # ---- 阶段 B：姓名页（旧版流程，或生日之后才出现）----
    f = muse_frame(tab) or f
    if 'Finish creating' in fbody(f) or find_any(f, ['css:input[aria-label="First name"]'], 0.8):
        log('  姓名页')
        fill_name(f, hm)
        shot(tab, 'name-filled')
        confirm(f, '姓名')

    f = muse_frame(tab) or f
    log('  提交后:', fbody(f)[:110])
    shot(tab, 'after-confirm')

    if dark_modal(f):
        log('RESULT: REJECT 深色弹窗（被拒）')
        return 1
    f2 = muse_frame(tab) or f
    b2 = fbody(f2)
    if "can't create" in b2 or 'can’t create' in b2:
        log('RESULT: REJECT cannot create')
        return 1

    # 风控：Meta 要求年龄确认（Upload ID / 信用卡 / 关联 IG-FB），账号已建好但不可用
    if age_blocked(b2):
        log('RESULT: RISK 风控拦截（Confirm your age 年龄确认页）')
        log('  出口只有上传证件/绑卡/关联 IG-FB，脚本无法自动化，不重试')
        shot(tab, 'risk-age')
        return 1

    # 地区限制页：账号已创建成功，只是 Muse 在当前出口地区未开放
    if ('waitlist' in b2.lower()
            or 'not available in your country' in b2.lower()):
        log('RESULT: OK_CREATED 账号已创建；Muse 在当前出口地区未开放（waitlist）')
        shot(tab, 'waitlist')
        return 0

    # 直接落到应用界面（已登录状态，Meta 跳过中间确认页）
    if ('Show in library' in b2 or 'side chats' in b2
            or 'Chats' in b2 or 'Hey ' in b2):
        shot(tab, 'app')
        post_login(tab, hm)
        log('RESULT: OK 已进入 Muse 应用（直达）')
        return 0

    if 'Continue with your Meta' in b2:
        try:
            hm.click_ele(f2.ele('xpath://button[normalize-space()="Continue"]', timeout=5))
            log('  再点 Continue')
            time.sleep(9)
        except Exception:
            pass
        f2 = muse_frame(tab) or f2
        b2 = fbody(f2)

    # 点完 Continue with your Meta 之后也可能落到年龄确认页
    if age_blocked(b2):
        log('RESULT: RISK 风控拦截（Confirm your age 年龄确认页）')
        log('  出口只有上传证件/绑卡/关联 IG-FB，脚本无法自动化，不重试')
        shot(tab, 'risk-age')
        return 1

    # 已有账号被识别 → Muse 引导页，再点一次 Continue 就进主界面
    if 'Get started with Muse' in b2 or 'Your personal AI agent' in b2:
        log('  已进入 Muse 引导页')
        shot(tab, 'muse-getstarted')
        entered = False
        for attempt in range(3):
            # 只点「可见」的 Continue，避开页面上隐藏的同名按钮
            pos = None
            try:
                pos = f2.run_js("""
                const bs=[...document.querySelectorAll('button,[role="button"]')]
                  .filter(function(e){
                    const t=(e.innerText||'').trim();
                    const b=e.getBoundingClientRect();
                    return t==='Continue' && b.width>40 && b.height>20;
                  });
                if(!bs.length) return 'none';
                const el=bs[bs.length-1];
                const b=el.getBoundingClientRect();
                el.click();
                return Math.round(b.x+b.width/2)+','+Math.round(b.y+b.height/2);
                """)
                log('  引导页 Continue(第%d次): %s' % (attempt + 1, pos))
            except Exception as e:
                log('  引导页点击异常', type(e).__name__)
            # 如果 JS 点击没生效，补一次真实鼠标点击
            if pos and pos != 'none':
                try:
                    cx, cy = [int(float(v)) for v in pos.split(',')]
                    time.sleep(1.0)
                    hm.click_xy(cx, cy)
                except Exception:
                    pass
            for _ in range(22):
                time.sleep(2)
                f2 = muse_frame(tab) or f2
                b = fbody(f2)
                if ('Get started with Muse' not in b
                        and 'Your personal AI agent' not in b):
                    entered = True
                    break
                if 'Chats' in b or 'Setting up' in b or 'Hey ' in b:
                    entered = True
                    break
            if entered:
                break
        f2 = muse_frame(tab) or f2
        b = fbody(f2)
        log('  引导页后:', b[:100])

        # Muse 首次会做后台初始化（Setting up Muse / Preparing…），可能要几分钟，
        # 这时不能关浏览器，等它进到主界面再填邀请码
        if 'Setting up' in b or 'Preparing' in b:
            log('  Muse 正在初始化，最多等 10 分钟（期间不关浏览器）')
            t_setup, tick = time.time(), 0
            while time.time() - t_setup < 600:
                time.sleep(10)
                f2 = muse_frame(tab) or f2
                b = fbody(f2)
                tick += 1
                if 'Chats' in b or 'Hey ' in b or 'Message' in b:
                    log('  初始化完成（%.0fs）' % (time.time() - t_setup))
                    break
                if tick % 6 == 0:
                    log('    仍在初始化: %s' % b[:80])
            shot(tab, 'after-setup')
            b = fbody(muse_frame(tab) or f2)

        if 'Chats' in b or 'Hey ' in b or 'Message' in b:
            shot(tab, 'app')
            post_login(tab, hm)
            log('RESULT: OK 已进入 Muse 应用')
            return 0
        log('RESULT: OK_APP 账号可用（停在 Muse 引导/加载页）:', b[:90])
        shot(tab, 'muse-partial')
        return 0

    if 'Sorry, something went wrong' in b2:
        log('  OIDC 报错页（成功态）—— 会话已建立，把 muse 重新拉起来')
        shot(tab, 'oidc-error')

        def app_here(secs=40, tag=''):
            """轮询等应用出现，返回 (frame, body)"""
            t0 = time.time()
            while time.time() - t0 < secs:
                time.sleep(3)
                fr0 = muse_frame(tab)
                b0 = fbody(fr0) if fr0 else ''
                if not b0:
                    continue
                if ('Chats' in b0 or 'Message' in b0 or 'Show in library' in b0
                        or 'side chats' in b0 or 'Hey ' in b0):
                    log('  应用已出现（%s, %.0fs）: %s'
                        % (tag, time.time() - t0, b0[:70]))
                    return fr0, b0
            fr0 = muse_frame(tab)
            log('  未进应用（%s）: %s' % (tag, (fbody(fr0) if fr0 else 'no-frame')[:90]))
            return fr0, (fbody(fr0) if fr0 else '')

        if ENTRY == 'proxy':
            # 代理会话是服务端保持登录态的，刷新/重开都会丢会话（会回到未登录营销页）。
            # 必须在同一个代理会话里导航：优先点 Meta 错误页自带的 "Go Back"，
            # 其次用代理工具栏的地址栏把内层网址改回 muse.ai。
            fr = inner_frame(tab) or muse_frame(tab)
            shot(tab, 'oidc-inner')
            if fr:
                try:
                    log('  OIDC 内层 frame:', (fr.url or '')[:70])
                    r = fr.run_js("""
                    const a=[...document.querySelectorAll('a,button,[role="button"],div,span')]
                      .find(function(e){return (e.innerText||'').trim()==='Go Back';});
                    if(!a) return 'none';
                    const q=a.getBoundingClientRect();
                    if(q.width<5||q.height<5) return 'none';
                    return Math.round(q.x+q.width/2)+','+Math.round(q.y+q.height/2);""")
                    log('  Go Back:', r)
                    if r and r != 'none':
                        cx, cy = [int(float(v)) for v in r.split(',')]
                        hm.click_xy(cx, cy)
                except Exception as e:
                    log('  点 Go Back 异常', type(e).__name__)
            fr, b = app_here(45, 'Go Back 后')
            shot(tab, 'after-back')

            # 兜底：把代理工具栏的地址栏改成 https://muse.ai/
            if not ('Chats' in b or 'Message' in b):
                try:
                    r = tab.run_js("""
                    const ins=[...document.querySelectorAll('input')].filter(function(e){
                      const q=e.getBoundingClientRect();
                      return q.top<80 && q.width>180 && q.height>12;
                    });
                    if(!ins.length) return 'none';
                    const e=ins[0]; const q=e.getBoundingClientRect();
                    e.focus();
                    return Math.round(q.x+q.width/2)+','+Math.round(q.y+q.height/2);""")
                    log('  代理地址栏:', r)
                    if r and r != 'none':
                        cx, cy = [int(float(v)) for v in r.split(',')]
                        hm.click_xy(cx, cy)
                        time.sleep(0.5)
                        clear_field(tab)
                        hm.type('https://muse.ai/', fast=True)
                        time.sleep(0.4)
                        press_enter(tab)
                        time.sleep(10)
                        solve_captcha(tab, hm)
                        shot(tab, 'proxy-url-nav')
                        fr, b = app_here(45, '地址栏导航后')
                except Exception as e:
                    log('  地址栏导航异常', type(e).__name__)
        else:
            try:
                tab.back()
            except Exception:
                pass
            fr, b = app_here(40, '后退后')
            shot(tab, 'after-back')

        # 兜底：直连模式刷新重来；代理模式不能刷新（会丢代理会话的登录态）
        if ENTRY != 'proxy' and not ('Chats' in b or 'Message' in b):
            log('  后退没进应用，刷新页面重新拉起 muse')
            try:
                tab.refresh()
            except Exception:
                pass
            time.sleep(10)
            fr, b = app_here(40, '刷新后')
            shot(tab, 'after-reload')

        # 兜底 2：iframe 可能停在营销页，点入口让它自己往下走
        for txt in ('Get started', 'Continue', 'Log in', 'Sign in'):
            if 'Chats' in b or 'Message' in b:
                break
            fr = muse_frame(tab) or fr
            if not fr:
                break
            try:
                r = fr.run_js(
                    "const a=[...document.querySelectorAll('button,a,[role=\"button\"]')]"
                    ".filter(function(e){const q=e.getBoundingClientRect();"
                    "return q.width>40&&q.height>20;})"
                    ".find(function(e){return (e.innerText||'').trim()===%s;});"
                    "if(a){a.click();return 1;}return 0;" % json.dumps(txt))
                if r == 1:
                    log('  点击入口:', txt)
                    time.sleep(6)
                    fr, b = app_here(25, '点 %s 后' % txt)
            except Exception:
                pass

        f3 = muse_frame(tab) or fr or f2
        b3 = fbody(f3)
        if 'Chats' in b3 or 'Message' in b3 or 'Show in library' in b3:
            shot(tab, 'app')
            post_login(tab, hm)
            log('RESULT: OK 已进入应用')
            return 0

        # Muse 首次会做后台初始化，等它进主界面
        if 'Setting up' in b3 or 'Preparing' in b3:
            log('  Muse 初始化中，最多等 10 分钟（期间不关浏览器）')
            t_setup = time.time()
            while time.time() - t_setup < 600:
                time.sleep(10)
                f3 = muse_frame(tab) or f3
                b3 = fbody(f3)
                if 'Chats' in b3 or 'Hey ' in b3 or 'Message' in b3:
                    log('  初始化完成（%.0fs）' % (time.time() - t_setup))
                    break
            shot(tab, 'after-setup')
            if 'Chats' in b3 or 'Message' in b3:
                shot(tab, 'app')
                post_login(tab, hm)
                log('RESULT: OK 已进入应用')
                return 0

        log('RESULT: PARTIAL OIDC 成功但未确认进应用:', b3[:110])
        shot(tab, 'oidc-partial')
        return 1

    log('RESULT: UNKNOWN 末态:', b2[:120])
    shot(tab, 'final')
    return 4


if __name__ == '__main__':
    try:
        rc = main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        log('EXCEPTION', type(e).__name__, e)
        rc = 4
    log('EXIT', rc)
    sys.exit(0)   # 始终 0，避免 Actions 因非零退出码跳过提交步骤

# -*- coding: utf-8 -*-
r"""
muse_check_gh.py —— 只检测邮箱是否已在 Muse(Meta) 注册【GitHub Actions 直连版】

做什么：
  * 不走代理，无头 Chrome 直连 muse.ai，在入口填邮箱并点 Continue（触发 Meta 发邮件）
  * 只读邮件判断，不输入验证码、不填生日/姓名、不登录、不填邀请码
  * 收到新 Meta 邮件后按主题/正文分类：
      Use code ... to log in / Login code        -> REGISTERED      已注册
      Confirm your email ... new Meta account    -> NOT_REGISTERED  未注册（新账号确认邮件）
      为你的新 Meta 账户验证邮箱                  -> NOT_REGISTERED  未注册（中文版确认邮件）
      Action needed on your Meta account         -> REGISTERED_FLAGGED  账号存在但被要求处理
  * 等不到任何新 Meta 邮件 -> UNKNOWN

环境变量：
  TARGET_EMAIL   要检测的邮箱；多个可用逗号/分号/空白分隔（逐个顺序检测）
  MAIL_API       邮件 API，默认 https://outlook.176468.xyz/api/external/emails
  MAIL_KEY       API Key（GitHub Secrets）
  CHECK_DIR      日志/结果输出目录，默认 coco_check
  MAIL_WAIT      等邮件秒数，默认 120

退出码：0 全部得出确定结论 / 2 有邮箱没等到邮件 / 4 环境错误
"""
import os
import re
import sys
import json
import time
import random

# Windows runner 控制台默认 cp1252，中文日志会抛 UnicodeEncodeError
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

from mail_outlook import MailReader, fetch as mail_fetch, code_in

TARGET_RAW = os.environ.get('TARGET_EMAIL', '').strip()
MAIL_KEY = os.environ.get('MAIL_KEY', '').strip()
CHECK_DIR = os.environ.get('CHECK_DIR', 'coco_check').strip() or 'coco_check'
MAIL_WAIT = int(os.environ.get('MAIL_WAIT', '120') or '120')

ENTRY_URLS = [
    'https://muse.ai/',
    'https://www.muse.ai/',
    'https://muse.ai/login',
]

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

T0 = time.time()


def log(*a):
    line = '[%6.1fs] %s' % (time.time() - T0, ' '.join(str(x) for x in a))
    print(line, flush=True)
    try:
        os.makedirs(CHECK_DIR, exist_ok=True)
        with open(os.path.join(CHECK_DIR, 'check.log'), 'a', encoding='utf-8') as fp:
            fp.write(line + '\n')
    except Exception:
        pass


# ============================ 页面工具（与 muse_reg_gh.py 同源，仅保留检测必需部分） ============================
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
        time.sleep(random.uniform(0.4, 0.8))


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


def find_any(f, selectors, timeout=1.2):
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
        e = find_any(tab, EMAIL_SELECTORS, 1.2)
        if e:
            return e
        time.sleep(1.5)
    return None


def diag(tab, tag=''):
    try:
        log('  [%s] URL=%s' % (tag, (tab.url or '')[:110]))
    except Exception:
        pass
    try:
        log('  [%s] TITLE=%s' % (tag, (tab.title or '')[:70]))
    except Exception:
        pass
    try:
        n = tab.run_js("return document.querySelectorAll('input').length")
        log('  [%s] input 数量=%s' % (tag, n))
    except Exception:
        pass
    try:
        btns = tab.run_js("return [...document.querySelectorAll('button,a')]"
                          ".map(e=>(e.innerText||'').trim()).filter(x=>x&&x.length<26).slice(0,12)")
        log('  [%s] 按钮=%s' % (tag, btns))
    except Exception:
        pass
    log('  [%s] BODY=%s' % (tag, fbody(tab)[:260]))


def hide_overlay(f):
    try:
        f.run_js("""[...document.querySelectorAll('button,div,a,span')].forEach(e=>{
            const x=(e.innerText||'').trim();
            if(x.startsWith('Learn more')) e.style.setProperty('display','none','important');
        }); return 1;""")
    except Exception:
        pass


def wait_ready(tab, secs=75):
    t0 = time.time()
    clicked = set()
    texts = ('Log in', 'Login', 'Sign in', 'Log In', 'Get started',
             'Continue with email', 'Sign up', 'Create new account', 'Continue')
    while time.time() - t0 < secs:
        if find_any(tab, EMAIL_SELECTORS, 1.0):
            return tab
        for txt in texts:
            if txt in clicked:
                continue
            try:
                r = tab.run_js(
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
    return tab


def fill_email(tab, hm, addr, tries=4):
    for i in range(tries):
        inp = find_input(tab, 40)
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
            st = cont_state(tab)
            log('  第%d次 值=%r Continue=%s' % (i + 1, val, st))
            if val == addr and st == 'enabled':
                return True
        except Exception as e:
            log('  第%d次 异常 %s' % (i + 1, type(e).__name__))
        time.sleep(random.uniform(1.5, 2.5))
    return False


# ============================ 邮件判定 ============================
def classify_meta_mail(m):
    """返回 (kind, 说明) 或 (None, ...)

    Meta 邮件主题/正文实测：
      登录： subject=Use code 480302 to log in
             body=... You can log into your Meta Account ... Login code 480302 ...
      注册： subject=Confirm your email for your new Meta account
                     / Confirm your email address for your new Meta account
                     / 为你的新 Meta 账户验证邮箱
             body=... Please confirm your email ... Confirmation code 485859 ...
    """
    subj = m.get('subject') or ''
    body = m.get('body') or m.get('bodyPreview') or ''
    frm = ((m.get('from') or {}).get('address') or '').lower()
    sl, bl = subj.lower(), body.lower()
    if 'meta' not in frm and 'meta' not in sl:
        return None, ''
    if ('log into your meta account' in bl or 'login code' in bl
            or re.search(r'\blog in\b', sl) or 'to log in' in sl):
        return 'REGISTERED', subj
    if 'action needed' in sl:
        return 'REGISTERED_FLAGGED', subj
    if ('confirm your email' in sl or '确认' in subj or '验证' in subj
            or 'confirmation code' in bl or 'confirm your email' in bl):
        return 'NOT_REGISTERED', subj
    return None, subj


def wait_meta_mail(reader, seen, target, timeout=120, interval=5):
    """轮询新邮件，找到 Meta 针对 target 的验证/登录邮件并分类。

    返回 (kind, mail_dict)；超时返回 (None, None)。
    """
    t0 = time.time()
    last_log = 0
    log('  [mail] 开始等邮件 别名=%s 主邮箱=%s 基线=%d 超时=%ds'
        % (reader.alias, reader.box, len(seen), timeout))
    while time.time() - t0 < timeout:
        time.sleep(interval)
        try:
            items = mail_fetch(reader.box, folder='all', top=15, include_body=1)
        except Exception as e:
            log('  [mail] 拉取失败 %s %s' % (type(e).__name__, e))
            continue
        fresh = [m for m in items if m.get('id') not in seen]
        # 优先：新到的 Meta 邮件
        found = []
        for m in fresh:
            kind, subj = classify_meta_mail(m)
            if not kind:
                continue
            body = m.get('body') or m.get('bodyPreview') or ''
            hit_addr = target.lower() in (subj + '\n' + body).lower()
            found.append((0 if kind == 'REGISTERED' else (1 if kind == 'REGISTERED_FLAGGED' else 2),
                          m, kind, subj, hit_addr))
        if found:
            # 同一轮多封：登录 > 需要处理 > 注册确认；同类型优先含目标地址的
            found.sort(key=lambda x: (x[0], 0 if x[4] else 1))
            _, m, kind, subj, hit_addr = found[0]
            frm = ((m.get('from') or {}).get('address') or '')
            ts = m.get('receivedDateTime') or ''
            log('  [mail] 收到 Meta 邮件 %.0fs | %s | 发件人=%s | 正文含目标地址=%s'
                % (time.time() - t0, subj[:70], frm, hit_addr))
            if not hit_addr:
                # 正文没写目标地址也很可能是别的别名同主邮箱的新邮件，继续等一小会儿看有没有匹配的
                log('  [mail] 警告：该邮件正文未出现 %s，仅按内容分类' % target)
            code = code_in(subj + '\n' + (m.get('body') or m.get('bodyPreview') or ''))
            log('  [mail] 分类=%s | 验证码=%s（不输入）' % (kind, code))
            return kind, m
        n = int(time.time() - t0)
        if n - last_log >= 30:
            last_log = n
            log('  [mail] 还在等邮件（%ds，已见新邮件 %d 封）' % (n, len(fresh)))
    log('  [mail] 等待超时（%ds）没收到新的 Meta 邮件' % timeout)
    return None, None


# ============================ 主流程 ============================
def check_one(p, email):
    """检测单个邮箱；返回 result dict"""
    res = {'email': email, 'result': 'ERROR', 'detail': '', 'subject': '',
           'sender': '', 'received': '', 'code': ''}
    tab = None
    try:
        reader = MailReader(email, log=log)
        log('===== 检测 %s | 别名=%s -> 主邮箱=%s =====' % (email, reader.alias, reader.box))

        f = None
        hm = None
        for i, url in enumerate(ENTRY_URLS, 1):
            try:
                tab = p.new_tab(url)
            except Exception as e:
                log('  新标签失败 %s %s' % (type(e).__name__, e))
                continue
            log('  打开直连入口%d: %s' % (i, url))
            time.sleep(random.uniform(9, 12))
            hm = Human(tab)
            for _ in range(random.randint(1, 2)):
                hm.move(random.randint(150, 800), random.randint(150, 600), steps=8)
                time.sleep(random.uniform(0.2, 0.5))
            f = wait_ready(tab, 45)
            if f and find_any(f, EMAIL_SELECTORS, 1.0):
                log('  入口%d 命中输入框' % i)
                break
            log('  入口%d 没找到输入框' % i)
            diag(tab, 'entry%d' % i)
            try:
                tab.close()
            except Exception:
                pass
            tab, f = None, None
        if not f or tab is None:
            res.update(result='ERROR', detail='NO_PAGE')
            log('  RESULT: ERROR NO_PAGE')
            return res

        hide_overlay(f)
        log('  页面:', fbody(f)[:70])

        if not fill_email(tab, hm, email):
            res.update(result='ERROR', detail='CONTINUE_DISABLED')
            log('  RESULT: ERROR CONTINUE_DISABLED')
            return res

        # 点 Continue 之前记基线，避免拿到旧邮件
        try:
            seen = set(reader.baseline())
            log('  邮件基线 %d 封' % len(seen))
            if not seen:
                raise RuntimeError('基线为空（主邮箱没拉到任何邮件或 API 异常）')
        except Exception as e:
            res.update(result='ERROR', detail='BASELINE_FAIL %s' % e)
            log('  RESULT: ERROR BASELINE_FAIL', e)
            return res

        try:
            btn = f.ele('xpath://button[normalize-space()="Continue"]', timeout=5)
            hm.click_ele(btn)
            log('  Continue 已点击', time.strftime('%H:%M:%S'))
        except Exception as e:
            res.update(result='ERROR', detail='CLICK_FAIL %s' % type(e).__name__)
            log('  RESULT: ERROR CLICK_FAIL', e)
            return res

        # 等进入验证码页（只确认邮箱已提交，不输入验证码）
        got_code_page = False
        for _ in range(15):
            time.sleep(2)
            try:
                if find_any(tab, CODE_SELECTORS, 0.5):
                    got_code_page = True
                    break
            except Exception:
                pass
        if got_code_page:
            log('  验证码页就绪（只等邮件，不输入验证码）')
        else:
            log('  没进验证码页（可能被拒/其他页面），仍以邮件为准')
            log('  当前页面:', fbody(tab)[:160])

        kind, m = wait_meta_mail(reader, seen, email, timeout=MAIL_WAIT)
        if not kind:
            res.update(result='UNKNOWN', detail='NO_MAIL_%ds' % MAIL_WAIT)
            log('  RESULT: UNKNOWN NO_MAIL')
            return res
        subj = m.get('subject') or ''
        frm = ((m.get('from') or {}).get('address') or '')
        ts = m.get('receivedDateTime') or ''
        body = m.get('body') or m.get('bodyPreview') or ''
        res.update(result=kind, detail=subj, subject=subj, sender=frm, received=ts,
                   code=code_in(subj + '\n' + body) or '')
        log('  RESULT: %s | %s | %s | %s' % (kind, subj, frm, ts))
        return res
    except Exception as e:
        res.update(result='ERROR', detail='%s %s' % (type(e).__name__, e))
        log('  检测异常:', type(e).__name__, e)
        return res
    finally:
        if tab is not None:
            try:
                tab.close()
            except Exception:
                pass


def main():
    try:
        os.makedirs(CHECK_DIR, exist_ok=True)
        old = os.path.join(CHECK_DIR, 'check.log')
        if os.path.exists(old):
            os.remove(old)
    except Exception:
        pass

    emails = [x.strip() for x in re.split(r'[,\s;，；]+', TARGET_RAW) if x.strip()]
    log('===== Muse 注册状态检测（Actions 直连，不输码）=====')
    log('待测邮箱(%d): %s' % (len(emails), ', '.join(emails) or '-'))
    if not emails:
        log('缺少 TARGET_EMAIL，退出'); return 4
    if not MAIL_KEY:
        log('缺少 MAIL_KEY（GitHub Secrets），退出'); return 4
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

    results = []
    try:
        for i, em in enumerate(emails, 1):
            log('')
            log('---------- [%d/%d] %s ----------' % (i, len(emails), em))
            res = check_one(p, em)
            results.append(res)
            if i < len(emails):
                time.sleep(random.uniform(2, 4))
    finally:
        try:
            p.quit()
        except Exception:
            pass

    log('')
    log('===== 汇总 =====')
    labels = {'REGISTERED': '已注册', 'NOT_REGISTERED': '未注册',
              'REGISTERED_FLAGGED': '已注册(需处理/Action needed)',
              'UNKNOWN': '未等到邮件', 'ERROR': '出错'}
    cnt = {}
    for r in results:
        k = r['result']
        cnt[k] = cnt.get(k, 0) + 1
        log('%-32s %-22s %s' % (r['email'], k, r.get('subject') or r.get('detail') or ''))
    log('统计: ' + ', '.join('%s=%d' % (labels.get(k, k), v) for k, v in cnt.items()))
    try:
        with open(os.path.join(CHECK_DIR, 'result.json'), 'w', encoding='utf-8') as fp:
            json.dump({'time': time.strftime('%Y-%m-%d %H:%M:%S'),
                       'summary': cnt, 'results': results}, fp, ensure_ascii=False, indent=2)
    except Exception as e:
        log('写 result.json 失败', e)

    ok = all(r['result'] in ('REGISTERED', 'NOT_REGISTERED', 'REGISTERED_FLAGGED') for r in results)
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())

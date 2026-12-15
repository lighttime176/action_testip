#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""mail_outlook.py —— 用自建 Outlook 邮件 API 收 Meta 验证码（替代 163 IMAP）

为什么换：Outlook -> 163 的转发经常延迟 10~25 分钟，甚至不到；
自建 API 直接走微软 Graph 读主邮箱，实测邮件到达即能拉到。

接口：GET https://outlook.176468.xyz/api/external/emails
  email   必填，必须是「已添加到后台的主邮箱」，填别名会 404
  folder  inbox / junkemail / deleteditems / all（取码用 all）
  top     条数，默认 10，上限 50
  includeBody=1 返回完整正文
返回 items 按 receivedDateTime 倒序。

别名邮件实际进主邮箱，接口不返回收件人字段，只能靠
「时间 + 发件人是 Meta + 主题/正文里的码」判断。

环境变量（GitHub Secrets）：
  MAIL_API  默认 https://outlook.176468.xyz/api/external/emails
  MAIL_KEY  API Key（不要写进公开仓库）
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

API = os.environ.get('MAIL_API', 'https://outlook.176468.xyz/api/external/emails').strip()
KEY = os.environ.get('MAIL_KEY', '').strip()

# 别名 -> 主邮箱（请求必须用主邮箱）
ALIAS_TO_MAIN = {
    "a1rhft6666@outlook.com": "corner176@outlook.com",
    "b1tgfjty667@outlook.com": "corner176@outlook.com",
    "c1dsfefe333@outlook.com": "corner176@outlook.com",
    "d1ykuo88@outlook.com": "corner176@outlook.com",
    "e1fdh5444@outlook.com": "corner176@outlook.com",
    "f1ghjfgh766@outlook.com": "corner176@outlook.com",
    "g1gfdbf44@outlook.com": "corner176@outlook.com",
    "h1fdsdv333@outlook.com": "corner176@outlook.com",
    "i1fghdfh5@outlook.com": "corner176@outlook.com",
    "j1fdbdf54@outlook.com": "corner176@outlook.com",
    "a1fsdfkk5@outlook.com": "cornerluossa@outlook.com",
    "b1gfhll9@outlook.com": "cornerluossa@outlook.com",
    "c1fafs222@outlook.com": "cornerluossa@outlook.com",
    "d1dsfg333@outlook.com": "cornerluossa@outlook.com",
    "e1dsfd222@outlook.com": "cornerluossa@outlook.com",
    "f1rytym78@outlook.com": "cornerluossa@outlook.com",
    "g1dsgsfdnn6@outlook.com": "cornerluossa@outlook.com",
    "h1cbhght555@outlook.com": "cornerluossa@outlook.com",
    "i1dsfsdf222@outlook.com": "cornerluossa@outlook.com",
    "j1fbvdf44@outlook.com": "cornerluossa@outlook.com",
    "a1dfgdty5@outlook.com": "cornerluossb@outlook.com",
    "b1uikyu77@outlook.com": "cornerluossb@outlook.com",
    "c1dsfddff33@outlook.com": "cornerluossb@outlook.com",
    "d1hkjgkk777@outlook.com": "cornerluossb@outlook.com",
    "e1gbfgh55@outlook.com": "cornerluossb@outlook.com",
    "f1jkhjk6@outlook.com": "cornerluossb@outlook.com",
    "g1bvcbyh6@outlook.com": "cornerluossb@outlook.com",
    "h1gdfg5555@outlook.com": "cornerluossb@outlook.com",
    "i1fgdf456@outlook.com": "cornerluossb@outlook.com",
    "j1fdgfd6@outlook.com": "cornerluossb@outlook.com",
    "a1nnhj666@outlook.com": "cornerluossc@outlook.com",
    "b1gfjyiji7@outlook.com": "cornerluossc@outlook.com",
    "c1fdggee33@outlook.com": "cornerluossc@outlook.com",
    "d1nbhhh66@outlook.com": "cornerluossc@outlook.com",
    "e1dfgh44@outlook.com": "cornerluossc@outlook.com",
    "f1fghgh55@outlook.com": "cornerluossc@outlook.com",
    "g1hgj77@outlook.com": "cornerluossc@outlook.com",
    "h1gbnbnm88@outlook.com": "cornerluossc@outlook.com",
    "i1fdgfgm766@outlook.com": "cornerluossc@outlook.com",
    "j1fdbfnn88@outlook.com": "cornerluossc@outlook.com",
    "a1fgrgrttt5@outlook.com": "cornerluossd@outlook.com",
    "b1ukiioo8@outlook.com": "cornerluossd@outlook.com",
    "c1fgr444@outlook.com": "cornerluossd@outlook.com",
    "d1nhnmm555@outlook.com": "cornerluossd@outlook.com",
    "e1fgnnn6@outlook.com": "cornerluossd@outlook.com",
    "f1gfhhn5@outlook.com": "cornerluossd@outlook.com",
    "g1bvnvn66@outlook.com": "cornerluossd@outlook.com",
    "h1bvnvn6699@outlook.com": "cornerluossd@outlook.com",
    "i1gddfg2222@outlook.com": "cornerluossd@outlook.com",
    "j1fdsvvbmm5@outlook.com": "cornerluossd@outlook.com",
    "a1gjyjju78@outlook.com": "cornerluosse@outlook.com",
    "b1jykii88@outlook.com": "cornerluosse@outlook.com",
    "c1jnhg66@outlook.com": "cornerluosse@outlook.com",
    "d1mghjhj766@outlook.com": "cornerluosse@outlook.com",
    "e1bgfdg5@outlook.com": "cornerluosse@outlook.com",
    "f1dfsadf344@outlook.com": "cornerluosse@outlook.com",
    "g1fgdbdf4@outlook.com": "cornerluosse@outlook.com",
    "h1gfhmmg55@outlook.com": "cornerluosse@outlook.com",
    "i1dfdgfg777@outlook.com": "cornerluosse@outlook.com",
    "j1fdgggmm66@outlook.com": "cornerluosse@outlook.com",
    "a1gjjkk78@outlook.com": "cornerluossf@outlook.com",
    "b1gjyyuu77@outlook.com": "cornerluossf@outlook.com",
    "c1fdgrr444@outlook.com": "cornerluossf@outlook.com",
    "d1nhjh6j6@outlook.com": "cornerluossf@outlook.com",
    "e1vbfgdb@outlook.com": "cornerluossf@outlook.com",
    "f1bnb66hn@outlook.com": "cornerluossf@outlook.com",
    "g1nvnvnn55@outlook.com": "cornerluossf@outlook.com",
    "h1nhvnh777@outlook.com": "cornerluossf@outlook.com",
    "i1ghbgfb66@outlook.com": "cornerluossf@outlook.com",
    "j1cbccb44@outlook.com": "cornerluossf@outlook.com",
    "a1gfdsg55@outlook.com": "cornerluossg@outlook.com",
    "b1rtu66@outlook.com": "cornerluossg@outlook.com",
    "c1fhgfh555@outlook.com": "cornerluossg@outlook.com",
    "d1dfg4g4@outlook.com": "cornerluossg@outlook.com",
    "e1dfbg44@outlook.com": "cornerluossg@outlook.com",
    "f1dfbfgh66@outlook.com": "cornerluossg@outlook.com",
    "g1mcvzaa3@outlook.com": "cornerluossg@outlook.com",
    "h1fddbf33@outlook.com": "cornerluossg@outlook.com",
    "i1dsfvsd33@outlook.com": "cornerluossg@outlook.com",
    "j1fdbnv55@outlook.com": "cornerluossg@outlook.com",
    "a1jghfj88@outlook.com": "cornerluossh@outlook.com",
    "b1ttjy777@outlook.com": "cornerluossh@outlook.com",
    "c1fdgrggg55@outlook.com": "cornerluossh@outlook.com",
    "d1gfhj76@outlook.com": "cornerluossh@outlook.com",
    "e1casdf44@outlook.com": "cornerluossh@outlook.com",
    "f1fdgbhg6@outlook.com": "cornerluossh@outlook.com",
    "g1bcbaa3@outlook.com": "cornerluossh@outlook.com",
    "h1vcbca333@outlook.com": "cornerluossh@outlook.com",
    "i1sfdsf3322@outlook.com": "cornerluossh@outlook.com",
    "j1dsfsdf44@outlook.com": "cornerluossh@outlook.com",
    "a1reter55@outlook.com": "cornerluossi@outlook.com",
    "b1dhtyh66@outlook.com": "cornerluossi@outlook.com",
    "c1fdgr3334@outlook.com": "cornerluossi@outlook.com",
    "d1hjgfyj66@outlook.com": "cornerluossi@outlook.com",
    "e1gfdh5@outlook.com": "cornerluossi@outlook.com",
    "f1fgdrfg5@outlook.com": "cornerluossi@outlook.com",
    "g1sdfsvd3@outlook.com": "cornerluossi@outlook.com",
    "h1vxcvs33@outlook.com": "cornerluossi@outlook.com",
    "i1ghgf55@outlook.com": "cornerluossi@outlook.com",
    "j1gfdfbh55@outlook.com": "cornerluossi@outlook.com",
}

META_FROM = 'meta.com'


def main_box(email):
    return ALIAS_TO_MAIN.get((email or '').strip().lower(), (email or '').strip())


def fetch(box, folder='all', top=20, keyword=None, include_body=1, retry=3):
    """拉某个主邮箱的邮件，返回 items（时间倒序）。SSL 偶发握手超时，内部重试。"""
    if not KEY:
        raise RuntimeError('MAIL_KEY 未设置')
    params = {'email': box, 'folder': folder, 'top': top, 'includeBody': include_body}
    if keyword:
        params['keyword'] = keyword
    url = API + '?' + urllib.parse.urlencode(params)
    last = None
    for i in range(retry):
        try:
            req = urllib.request.Request(url, headers={'X-API-Key': KEY, 'User-Agent': 'wb'})
            body = urllib.request.urlopen(req, timeout=45).read()
            d = json.loads(body.decode('utf-8', 'ignore'))
            if not d.get('success'):
                raise RuntimeError(d.get('error') or 'API 返回失败')
            return ((d.get('data') or {}).get('items')) or []
        except Exception as e:
            last = e
            if i < retry - 1:
                time.sleep(2 + i * 2)
    raise last


def code_in(text):
    """从主题+正文里提取验证码：Meta 是 6 位数字"""
    for pat in (r'(?<!\d)(\d{6})(?!\d)', r'(?<!\d)(\d{4,8})(?!\d)'):
        m = re.findall(pat, text or '')
        if m:
            return m[0]
    return None


class MailReader:
    """按别名取码。baseline() 先记下已有邮件，之后只认新到的。"""

    def __init__(self, email, log=print):
        self.alias = (email or '').strip()
        self.box = main_box(self.alias)
        self.log = log

    def pick(self, items):
        """优先取来自 Meta 的验证码邮件，取最新那封"""
        for m in items:
            frm = ((m.get('from') or {}).get('address') or '').lower()
            subj = m.get('subject') or ''
            if META_FROM in frm or 'code' in subj.lower() or 'Meta' in subj:
                return m
        return items[0] if items else None

    def latest(self):
        try:
            items = fetch(self.box, top=12)
        except Exception as e:
            self.log('    [mail] 拉取失败 %s %s' % (type(e).__name__, e))
            return None
        return self.pick(items)

    def baseline(self):
        """返回当前最新邮件 id 集合（防拿旧码）

        只要 id，不要正文（includeBody=0），否则 15 封完整正文能拉 50 秒。
        """
        try:
            return {m['id'] for m in fetch(self.box, top=15, include_body=0)}
        except Exception as e:
            self.log('    [mail] 基线失败 %s %s' % (type(e).__name__, e))
            return set()

    def wait_code(self, seen=None, timeout=300, interval=5):
        """轮询新邮件取码。seen 为 None 时以当前为基线。"""
        seen = set(seen or ())
        t0 = time.time()
        self.log('    [mail] 开始等码 邮箱=%s 主邮箱=%s 基线=%d'
                 % (self.alias, self.box, len(seen)))
        last_log = 0
        while time.time() - t0 < timeout:
            time.sleep(interval)
            try:
                items = fetch(self.box, top=8)
            except Exception as e:
                self.log('    [mail] 拉取失败 %s %s' % (type(e).__name__, e))
                continue
            fresh = [m for m in items if m['id'] not in seen]
            for m in fresh:
                text = (m.get('subject') or '') + '\n' + (m.get('body') or m.get('bodyPreview') or '')
                frm = ((m.get('from') or {}).get('address') or '').lower()
                if META_FROM not in frm and 'code' not in (m.get('subject') or '').lower():
                    continue
                c = code_in(text)
                if c:
                    self.log('    [mail] 收到码 %s（%.0fs）| %s' % (c, time.time() - t0, m.get('subject')))
                    return c
                self.log('    [mail] 新邮件但没码: %s' % (m.get('subject') or '')[:60])
            n = int(time.time() - t0)
            if n - last_log >= 30:
                last_log = n
                self.log('    [mail] 还在等码（%ds，已见 %d 封）' % (n, len(items)))
        self.log('    [mail] 超时没取到码（%ds）' % timeout)
        return None


if __name__ == '__main__':
    import sys
    em = sys.argv[1] if len(sys.argv) > 1 else 'corner176@outlook.com'
    r = MailReader(em)
    print('别名', r.alias, '-> 主邮箱', r.box)
    m = r.latest()
    if m:
        print(m.get('receivedDateTime'), '|', m.get('subject'), '|',
              (m.get('from') or {}).get('address'))
        print('提取码:', code_in((m.get('subject') or '') + '\n' + (m.get('body') or m.get('bodyPreview') or '')))
    else:
        print('没拉到邮件')

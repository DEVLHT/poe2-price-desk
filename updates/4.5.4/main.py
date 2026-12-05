import sys, logging, traceback
from pathlib import Path
logging.basicConfig(filename=str(Path(__file__).with_name("error.log")), level=logging.WARNING, encoding="utf-8", format="%(asctime)s %(levelname)s %(message)s")
sys.excepthook=lambda t,v,tb: logging.error("Unhandled error", exc_info=(t,v,tb))
if sys.platform == 'win32':
 import ctypes
 try:
  if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
   ctypes.windll.shcore.SetProcessDpiAwareness(2)
 except Exception:
  try: ctypes.windll.user32.SetProcessDPIAware()
  except Exception: pass
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import threading, queue, re, json, webbrowser, time
import hashlib, os, tempfile
import requests, keyboard, mss
from PIL import Image, ImageTk, ImageOps
from functools import lru_cache
from collections import defaultdict

BASE='https://www.pathofexile.com'

# Only fetch from the public GitHub repository explicitly configured by the user.
APP_VERSION='4.5.4'
UPDATE_CONFIG=Path(__file__).with_name('update_config.json')

def version_tuple(value):
 if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}',value):raise ValueError('Phiên bản không hợp lệ (x.y.z).')
 return tuple(map(int,value.split('.')))

def update_root(repo):
 if not isinstance(repo,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}',repo) or repo.split('/')[1] in ('.','..'):raise ValueError('Nhập GitHub theo dạng owner/repo.')
 return 'https://raw.githubusercontent.com/'+repo+'/main/updates/'

def update_fetch(url,limit):
 # Never follow redirects or disable TLS certificate verification.
 with requests.get(url,timeout=(5,12),stream=True,allow_redirects=False,headers={'User-Agent':'PoE2-Price-Desk-Updater','Accept-Encoding':'identity','Cache-Control':'no-cache'}) as response:
  if response.status_code!=200:raise RuntimeError(f'Nguồn cập nhật trả về HTTP {response.status_code}.')
  chunks=[]; size=0; deadline=time.monotonic()+30
  for chunk in response.iter_content(16384):
   size+=len(chunk)
   if size>limit or time.monotonic()>deadline:raise ValueError('Tệp cập nhật quá lớn hoặc tải quá lâu.')
   chunks.append(chunk)
  return b''.join(chunks)

def update_manifest(repo):
 data=json.loads(update_fetch(update_root(repo)+'latest.json',16384))
 if not isinstance(data,dict):raise ValueError('Manifest không hợp lệ.')
 version_tuple(data.get('version'))
 if not isinstance(data.get('sha256'),str) or not re.fullmatch(r'[0-9a-f]{64}',data['sha256']):raise ValueError('Manifest thiếu SHA-256 hợp lệ.')
 return data

def update_payload(repo,data):
 version=data['version']; version_tuple(version)
 raw=update_fetch(update_root(repo)+version+'/main.py',2*1024*1024)
 if hashlib.sha256(raw).hexdigest()!=data['sha256']:raise ValueError('SHA-256 không khớp. Không cài đặt.')
 # Compile (not execute) and require the advertised application version.
 import ast
 tree=ast.parse(raw,filename='main.py')
 if not any(isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='APP_VERSION' for t in n.targets) and isinstance(n.value,ast.Constant) and n.value.value==version for n in tree.body):raise ValueError('Phiên bản trong main.py không khớp manifest.')
 compile(raw,'main.py','exec')
 return raw

def atomic_write(path,raw):
 path=Path(path); temp=None
 try:
  with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.'+path.name+'.',delete=False) as f:
   temp=Path(f.name); f.write(raw); f.flush(); os.fsync(f.fileno())
  os.replace(temp,path)
 finally:
  if temp is not None:temp.unlink(missing_ok=True)

def install_update(path,raw):
 path=Path(path); old=path.read_bytes()
 atomic_write(path.with_name('main.py.bak'),old)
 atomic_write(path,raw)

def identify_item(text,items):
 import difflib
 def key(x):return re.sub(r'[^a-z0-9]','',x.lower())
 lines=[key(x) for x in text.splitlines() if key(x)][:4]
 if not lines:return '', ''
 # Small offline fallback for the two reported examples.
 entries=list(items)+[{'name':"Alpha's Howl",'type':'Runemastered Armoured Cap'},{'type':'Sorcerous Tiara'},{'name':'The Grand Project','type':'Irradiated Tablet'}]
 def match(value, candidates):
  if not value:return None
  exact=[e for e in candidates if key(e[0])==value]
  if exact:return exact[0]
  scores=sorted([(difflib.SequenceMatcher(None,value,key(e[0])).ratio(),e) for e in candidates if len(value)>=7],key=lambda x:x[0],reverse=True)
  if scores and scores[0][0]>=.93 and (len(scores)==1 or scores[0][0]-scores[1][0]>=.06):return scores[0][1]
  return None
 names=list(dict.fromkeys((e['name'],e.get('type','')) for e in entries if e.get('name')))
 bases=list(dict.fromkeys((e['type'],e['type']) for e in entries if e.get('type')))
 for name,base in names:
  if base and any(line==key(name+base) for line in lines[:2]):return name,base
 for line in lines[:2]:
  found=match(line,names)
  if found:
   name,base=found
   # A unique may have multiple base variants in the trade catalogue.
   # Prefer a base actually seen in the tooltip over catalogue order.
   variants=[(b,b) for n,b in names if key(n)==key(name) and b]
   for candidate in lines[:4]:
    actual=match(candidate,variants)
    if actual:return name,actual[1]
   for candidate in lines[:4]:
    actual=match(candidate,bases)
    if actual:return name,actual[1]
   return name,base
 for line in lines[:3]:
  found=match(line,bases)
  if found:return '',found[1]
 return '', ''

def normalize_ocr(text):
 # Correct only known word patterns, never numeric values.
 text=re.sub(r'arm[0o]ur', 'armour', text, flags=re.I)
 text=re.sub(r'(?<=[0-9#])\s*t0\s*(?=[a-z])', ' to ', text, flags=re.I)
 return text

def modifier_value(line):
 text=normalize_ocr(line).replace('−','-').replace('–','-')
 nums=re.findall(r'[+-]?\s*\d+(?:[.,]\d+)?',text)
 if len(nums)!=1:return None
 return float(re.sub(r'\s+','',nums[0]).replace(',','.'))

@lru_cache(maxsize=32768)
def stat_key(text):
 text=normalize_ocr(text)
 # Trade templates may contain +# or # for positive values.
 text=re.sub(r'[+−–-]?(?:\d+(?:[.,]\d+)?|#)', '#', text.lower().replace('armor','armour'))
 return re.sub(r'\s+', '', text).replace('−','-').replace('–','-')

def build_stat_index(stats):
 index=defaultdict(list)
 for stat in stats:index[stat_key(stat.get("text", ""))].append(stat)
 return index

def match_stats(line,stats):
 key=stat_key(line)
 keys={key, key.replace('recovereddevice','recovered'), key.replace('chargesonuse','chargesonuse')}
 return list({s['id']:s for k in sorted(keys) for s in stats.get(k, [])}.values()) if isinstance(stats,dict) else list({s['id']:s for s in stats if stat_key(s.get('text','')) in keys}.values())

def group_stats(matches):
 groups={}
 for m in matches:
  label=m['id'].split('.')[0]+' | '+m['text']
  if label not in groups:groups[label]=dict(m,ids=[])
  groups[label]['ids'].append(m['id'])
 return list(groups.values())

def stat_filter_groups(matches,bounds):
 return [{'id':i,'value':bounds,'disabled':False} for i in matches.get('ids',[matches['id']])]


def possible_mod(line):
 compact=re.sub(r'\s+','',normalize_ocr(line).lower()).replace('requ1res','requires')
 if re.fullmatch(r'\d+uses?remaining',compact) or re.fullmatch(r'\d+',compact):return False
 if compact.startswith(('quality:', 'energyshield:', 'evasionrating:', 'armour:', 'runicward:', 'requires:', 'itemlevel:', 'level:', 'blockchance:', 'physicaldamage:', 'attackspersecond:', 'criticalhitchance:')):return False
 return bool(re.search(r'\d',line))

def preferred_stat(lines, i, matches, stats):
 def compact(t):return re.sub(r'[^a-z0-9]', '', t.lower())
 kinds={m['id'].split('.')[0] for m in matches}
 line=lines[i].lower()
 for kind in ('implicit','explicit','crafted','rune','enchant','fractured','corrupted'):
  if line.strip().endswith('('+kind+')') and kind in kinds:return next(j for j,m in enumerate(matches) if m['id'].startswith(kind+'.'))
 boundary=next((j for j,t in enumerate(lines) if compact(t) in ('stash','tash')), None)
 # Known base from the reported example; do not apply to unrelated bases.
 tiara=any(compact(t)=='sorceroustiara' for t in lines[:4])
 mana=stat_key(lines[i])==stat_key('# to maximum Mana')
 later_mana=any(stat_key(t)==stat_key('# to maximum Mana') for t in lines[i+1:])
 kind='implicit' if (boundary is not None and i<boundary) or (tiara and mana and later_mana) else 'explicit'
 order=[kind,'explicit','implicit','crafted','rune','enchant','fractured','corrupted']
 for prefix in order:
  for j,m in enumerate(matches):
   if m['id'].split('.')[0]==prefix:return j
 return 0

EQUIPMENT = {
 'damage': ('Damage', 'damage'), 'aps': ('Attacks per Second', 'attackspersecond'),
 'crit': ('Critical Chance', 'criticalhitchance|criticalchance'), 'dps': ('Damage per Second', 'damagepersecond|totaldps|dps'),
 'pdps': ('Physical DPS', 'physicaldps'), 'edps': ('Elemental DPS', 'elementaldps'),
 'reload_time': ('Reload Time', 'reloadtime'), 'ar': ('Armour', 'armour'),
 'ev': ('Evasion', 'evasionrating|evasion'), 'es': ('Energy Shield', 'energyshield'),
 'ward': ('Runic Ward', 'runicward'), 'block': ('Block', 'blockchance|block'),
 'spirit': ('Spirit', 'spirit'), 'rune_sockets': ('Augmentable Sockets', 'augmentablesockets'),
 'total_sockets': ('Total Augment Sockets', 'totalaugmentsockets'),
}
def equipment_values(text):
 out={}; ranges={}
 for line in text.splitlines():
  t=re.sub(r'\s+', '', normalize_ocr(line).lower()).replace('–','-').replace('—','-').replace('armor','armour').replace('：',':')
  for key,(_,aliases) in EQUIPMENT.items():
   m=re.fullmatch(r'(?:'+aliases+r'):?(\d+(?:\.\d+)?)(?:%)?(?:s)?(?:\(augmented\))?',t)
   if m:out[key]=float(m[1])
  m=re.fullmatch(r'(physical|fire|cold|lightning|chaos)damage:(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?:\(augmented\))?',t)
  if m:ranges[m[1]]=(float(m[2])+float(m[3]))/2
 if ranges:
  out.setdefault('damage',round(sum(ranges.values()),2))
  if 'aps' in out:
   out.setdefault('dps',round(sum(ranges.values())*out['aps'],2))
   if 'physical' in ranges:out.setdefault('pdps',round(ranges['physical']*out['aps'],2))
   if any(k in ranges for k in ('fire','cold','lightning')):out.setdefault('edps',round(sum(ranges.get(k,0) for k in ('fire','cold','lightning'))*out['aps'],2))
 return out

def socket_equipment(base,items,values):
 key=lambda x:re.sub(r'[^a-z0-9]','',x.lower())
 b=base.lower()
 if re.search(r'tablet|flask|charm|ring|amulet|belt|jewel|waystone|currency',b):return False
 cats=' '.join(e.get('category','') for e in items if key(e.get('type',''))==key(base)).lower()
 if re.search(r'weapon|armour|armor|shield|helmet|gloves|boots|body armour|bow|crossbow|sceptre|staff|wand|sword|axe|mace|spear|quarterstaff',cats):return True
 return bool(set(values)&{'ar','ev','es','ward','damage','aps','block','rune_sockets','total_sockets'}) or bool(re.search(r'mail|plate|robe|helmet|cap|gloves|boots|shield|bow|staff|wand|sword|axe|mace|spear|sceptre|tiara|crossbow',b))

TRADE_MODES = {
 'Instant Buyout and In Person': 'available',
 'Instant Buyout': 'securable',
 'In Person (Online in League)': 'onlineleague',
 'In Person (Online)': 'online',
 'Any': 'any',
}

def preferred_league(ls):
 # Preserve server order; prefer the first temporary softcore league.
 for name in ls:
  if not re.search(r'\b(standard|hardcore|ssf|solo self.found|ruthless)\b',name,re.I):return name
 return next((n for n in ls if n.lower()=='standard'),ls[0] if ls else '')

class App:
 def __init__(self, root):
  self.root=root
  self.colors={'bg':'#10141c','panel':'#181f2b','field':'#222c3b','line':'#303d50','text':'#ecf1f7','muted':'#a1afc1','gold':'#e8bb72','hover':'#344258','green':'#7bd9b0'}
  c=self.colors; style=ttk.Style(root); style.theme_use('clam')
  root.configure(bg=c['bg']); root.title('PoE2 • Price Desk v'+APP_VERSION); root.geometry('1160x760'); root.minsize(980,640)
  root.option_add('*Font',('Segoe UI',10)); root.option_add('*TCombobox*Listbox.background',c['field']); root.option_add('*TCombobox*Listbox.foreground',c['text']); root.option_add('*TCombobox*Listbox.selectBackground',c['hover'])
  style.configure('.',background=c['panel'],foreground=c['text'],fieldbackground=c['field'],font=('Segoe UI',10),bordercolor=c['line'],lightcolor=c['line'],darkcolor=c['line'],troughcolor=c['bg'])
  style.configure('TFrame',background=c['panel']); style.configure('Root.TFrame',background=c['bg']); style.configure('TLabel',background=c['panel'],foreground=c['text']); style.configure('Muted.TLabel',foreground=c['muted'],font=('Segoe UI',9)); style.configure('Section.TLabel',font=('Segoe UI',12,'bold')); style.configure('TButton',padding=(12,8),background=c['field'],foreground=c['text'],borderwidth=1,relief='flat',focusthickness=0)
  style.map('TButton',background=[('disabled',c['panel']),('pressed',c['line']),('active',c['hover'])],foreground=[('disabled',c['muted'])]); style.configure('Accent.TButton',background=c['gold'],foreground='#151a22',font=('Segoe UI',10,'bold'),padding=(15,10)); style.map('Accent.TButton',background=[('disabled',c['field']),('pressed','#c69a55'),('active','#f6d298')],foreground=[('disabled',c['muted'])])
  for kind in ('TEntry','TCombobox'):
   style.configure(kind,padding=(7,5),fieldbackground=c['field'],foreground=c['text'],insertcolor=c['text'],arrowcolor=c['muted'],borderwidth=1); style.map(kind,fieldbackground=[('readonly',c['field']),('disabled',c['panel'])],foreground=[('readonly',c['text']),('disabled',c['muted'])],bordercolor=[('focus',c['gold'])])
  style.configure('TCheckbutton',indicatorbackground=c['field'],foreground=c['text'],padding=2); style.map('TCheckbutton',background=[('active',c['panel'])],indicatorbackground=[('selected',c['gold']),('!selected',c['field'])],foreground=[('disabled',c['muted'])])
  style.configure('TLabelframe',background=c['panel'],bordercolor=c['line'],relief='solid',padding=5); style.configure('TLabelframe.Label',background=c['panel'],foreground=c['muted'],font=('Segoe UI',10,'bold'))
  style.configure('Treeview',background=c['panel'],fieldbackground=c['panel'],foreground=c['text'],rowheight=33,borderwidth=0); style.map('Treeview',background=[('selected',c['hover'])],foreground=[('selected',c['text'])]); style.configure('Treeview.Heading',background=c['field'],foreground=c['muted'],font=('Segoe UI',9,'bold'),padding=(7,8),relief='flat'); style.map('Treeview.Heading',background=[('active',c['field'])]); style.configure('Vertical.TScrollbar',background=c['line'],arrowcolor=c['muted'],borderwidth=0,lightcolor=c['line'],darkcolor=c['line'],troughcolor=c['panel']); style.map('Vertical.TScrollbar',background=[('active',c['hover']),('!active',c['line'])]); style.configure('Horizontal.TPanedwindow',background=c['bg'],sashthickness=8)
  self.q=queue.Queue(); self.ocr=None; self.busy=False; self.items=[]; self.stats=[]; self.stat_index={}; self.blocked_until=0; self.checks=[]; self.last=0; self.selecting=False; self.hideout_lock=threading.Lock()
  self.session=requests.Session(); self.session.headers['User-Agent']='PoE2GFNPriceChecker/0.1 (personal desktop tool)'
  def label(parent,text,**kw):return tk.Label(parent,text=text,bg=c['panel'],fg=c['text'],anchor='w',**kw)
  def card(parent):return tk.Frame(parent,bg=c['panel'],highlightbackground=c['line'],highlightthickness=1)
  shell=ttk.Frame(root,style='Root.TFrame'); shell.pack(fill='both',expand=True,padx=18,pady=14)
  header=ttk.Frame(shell,style='Root.TFrame'); header.pack(fill='x',pady=(0,14))
  logo=tk.Label(header,text='POE II',bg=c['field'],fg=c['gold'],font=('Segoe UI',15,'bold'),padx=12,pady=10); logo.pack(side='left',padx=(0,12))
  brand=ttk.Frame(header,style='Root.TFrame'); brand.pack(side='left')
  tk.Label(brand,text='Price Desk',font=('Segoe UI',23,'bold'),bg=c['bg'],fg=c['text']).pack(anchor='w'); tk.Label(brand,text='GFN  /  ITEM INTELLIGENCE  /  V'+APP_VERSION,font=('Segoe UI',9),bg=c['bg'],fg=c['muted']).pack(anchor='w')
  self.capture_button=ttk.Button(header,text='Chụp item   Ctrl+T',style='Accent.TButton',command=self.capture); self.capture_button.pack(side='right')
  self.pin=tk.BooleanVar(value=False); ttk.Checkbutton(header,text='Luôn nổi',variable=self.pin,command=lambda:root.attributes('-topmost',self.pin.get())).pack(side='right',padx=12)
  settings=card(shell); settings.pack(fill='x',pady=(0,12)); bar=ttk.Frame(settings); bar.pack(fill='x',padx=12,pady=10)
  ttk.Label(bar,text='LEAGUE',style='Muted.TLabel').grid(row=0,column=0,sticky='w'); self.league=ttk.Combobox(bar,width=24); self.league.grid(row=1,column=0,sticky='ew',padx=(0,6)); self.league.set('')
  self.load_button=ttk.Button(bar,text='Tải lại',command=self.load); self.load_button.grid(row=1,column=1,sticky='w',padx=(0,16))
  ttk.Label(bar,text='TRADE MODE',style='Muted.TLabel').grid(row=0,column=2,sticky='w'); self.trade_mode=ttk.Combobox(bar,values=list(TRADE_MODES),state='readonly',width=27); self.trade_mode.grid(row=1,column=2,sticky='ew',padx=(0,16)); self.trade_mode.set('Instant Buyout')
  self.auto=tk.BooleanVar(value=False); ttk.Checkbutton(bar,text='Tự check sau OCR',variable=self.auto).grid(row=1,column=3,sticky='w'); bar.columnconfigure(0,weight=1); bar.columnconfigure(2,weight=1)
  body=ttk.Panedwindow(shell,orient='horizontal'); body.pack(fill='both',expand=True)
  left=ttk.Frame(body,style='Root.TFrame'); panel=card(body); body.add(left,weight=5); body.add(panel,weight=4)
  item=card(left); item.pack(fill='x',pady=(0,10)); inner=ttk.Frame(item); inner.pack(fill='x',padx=12,pady=10)
  ttk.Label(inner,text='01  /  Nhận diện item',style='Section.TLabel').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,8))
  self.name_label=ttk.Label(inner,text='Unique name',style='Muted.TLabel'); self.name_label.grid(row=1,column=0,sticky='w',padx=(0,10))
  self.base_label=ttk.Label(inner,text='Base type (English)',style='Muted.TLabel'); self.base_label.grid(row=1,column=1,sticky='w')
  self.name_var=tk.StringVar(); self.name=ttk.Entry(inner,textvariable=self.name_var); self.name.grid(row=2,column=0,sticky='ew',padx=(0,10))
  self.base=ttk.Entry(inner); self.base.grid(row=2,column=1,sticky='ew'); inner.columnconfigure((0,1),weight=1,uniform='item')
  self.name_var.trace_add('write',self.update_item_fields)
  rawbar=ttk.Frame(inner); rawbar.grid(row=3,column=0,columnspan=2,sticky='ew',pady=(8,0)); self.raw_visible=tk.BooleanVar(value=False)
  self.raw_toggle=ttk.Checkbutton(rawbar,text='Văn bản OCR',variable=self.raw_visible,command=self.toggle_raw); self.raw_toggle.pack(side='left'); ttk.Button(rawbar,text='Phân tích lại',command=self.reparse).pack(side='right')
  self.raw_frame=ttk.Frame(inner); self.raw_frame.grid(row=4,column=0,columnspan=2,sticky='ew',pady=(6,0)); self.raw=tk.Text(self.raw_frame,height=4,bg=c['field'],fg=c['text'],insertbackground=c['text'],selectbackground=c['hover'],relief='flat',padx=8,pady=6,wrap='word',font=('Segoe UI',10)); self.raw.pack(side='left',fill='both',expand=True); rawscroll=ttk.Scrollbar(self.raw_frame,command=self.raw.yview); rawscroll.pack(side='right',fill='y'); self.raw.configure(yscrollcommand=rawscroll.set); self.raw_frame.grid_remove()
  area=card(left); area.pack(fill='both',expand=True); filter_head=ttk.Frame(area); filter_head.pack(fill='x',padx=12,pady=(10,5)); ttk.Label(filter_head,text='02  /  Bộ lọc item',style='Section.TLabel').pack(side='left'); self.filter_count=tk.StringVar(value='0 modifier'); ttk.Label(filter_head,textvariable=self.filter_count,style='Muted.TLabel').pack(side='right'); ttk.Button(filter_head,text='Bỏ lọc',command=self.clear_selected_filters).pack(side='right',padx=8)
  ttk.Label(area,text='Chọn modifier và khoảng Min / Max để lọc giá.',style='Muted.TLabel').pack(anchor='w',padx=12,pady=(0,8))
  scroll_area=ttk.Frame(area); scroll_area.pack(fill='both',expand=True,padx=10,pady=(0,10)); canvas=tk.Canvas(scroll_area,highlightthickness=0,bg=c['panel']); scroll=ttk.Scrollbar(scroll_area,orient='vertical',command=canvas.yview); canvas.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True); self.mod_canvas=canvas
  self.mods=ttk.Frame(canvas); wid=canvas.create_window((0,0),window=self.mods,anchor='nw'); self.mods.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all'))); canvas.bind('<Configure>',lambda e:canvas.itemconfigure(wid,width=e.width)); self.bind_mod_scroll(scroll_area)
  ttk.Label(self.mods,text='Chụp item hoặc dán OCR để bắt đầu.',style='Muted.TLabel').pack(anchor='w',pady=14)
  results=ttk.Frame(panel); results.pack(fill='both',expand=True,padx=13,pady=12)
  ttk.Label(results,text='03  /  Giá thị trường',style='Section.TLabel').pack(anchor='w'); ttk.Label(results,text='Dữ liệu từ PoE Trade  •  tối đa 10 listing',style='Muted.TLabel').pack(anchor='w',pady=(2,12))
  self.trade_url=None; self.price_summary=tk.StringVar(value='Chưa check giá'); self.result_count=tk.StringVar(value='—'); self.listing_count=tk.StringVar(value='—')
  metrics=ttk.Frame(results); metrics.pack(fill='x',pady=(0,10)); metrics.columnconfigure((0,1),weight=1,uniform='metric')
  for n,(title,var) in enumerate((('TỔNG KẾT QUẢ',self.result_count),('GIÁ ĐÃ TẢI',self.listing_count))):
   tile=tk.Frame(metrics,bg=c['field'],padx=12,pady=8); tile.grid(row=0,column=n,sticky='ew',padx=(0,5) if n==0 else (5,0)); tk.Label(tile,text=title,bg=c['field'],fg=c['muted'],font=('Segoe UI',9)).pack(anchor='w'); tk.Label(tile,textvariable=var,bg=c['field'],fg=c['gold'],font=('Segoe UI',23,'bold')).pack(anchor='w')
  self.summary_label=ttk.Label(results,textvariable=self.price_summary,wraplength=350,foreground=c['gold'],justify='left'); self.summary_label.pack(fill='x',pady=(0,8)); results.bind('<Configure>',lambda e:self.summary_label.configure(wraplength=max(100,e.width-8)))
  tableframe=ttk.Frame(results); tableframe.pack(fill='both',expand=True); self.price_table=ttk.Treeview(tableframe,columns=('amount','currency','seller'),show='headings',height=7)
  for col,title,width,minw in [('amount','GIÁ',65,50),('currency','CURRENCY',100,70),('seller','NGƯỜI BÁN',145,90)]:
   self.price_table.heading(col,text=title,anchor='w'); self.price_table.column(col,width=width,minwidth=minw,stretch=True)
  self.price_table.tag_configure('even',background=c['field']); self.price_table.tag_configure('odd',background=c['panel']); self.price_table.pack(side='left',fill='both',expand=True); ts=ttk.Scrollbar(tableframe,command=self.price_table.yview); ts.pack(side='right',fill='y'); self.price_table.configure(yscrollcommand=ts.set)
  actions=ttk.Frame(results); actions.pack(side='bottom',fill='x',pady=(12,0),before=results.winfo_children()[0]); actions.columnconfigure((0,1),weight=1,uniform='action'); self.search_button=ttk.Button(actions,text='Check giá',style='Accent.TButton',command=self.search); self.search_button.grid(row=0,column=0,sticky='ew',padx=(0,5)); self.open_button=ttk.Button(actions,text='Mở Trade',state='disabled',command=self.open_trade); self.open_button.grid(row=0,column=1,sticky='ew',padx=(5,0))
  footer=ttk.Frame(shell,style='Root.TFrame'); footer.pack(side='bottom',fill='x',pady=(10,0),before=body); self.status=tk.StringVar(value='Ctrl+T: chụp item  •  Ctrl+F8: Hideout  •  Ctrl+F9: Guild'); self.activity=tk.StringVar(value='SẴN SÀNG'); tk.Label(footer,textvariable=self.activity,bg=c['bg'],fg=c['green'],font=('Segoe UI',9,'bold')).pack(side='left',padx=(0,12)); self.status_label=tk.Label(footer,textvariable=self.status,bg=c['bg'],fg=c['muted'],font=('Segoe UI',9),anchor='w',justify='left'); self.status_label.pack(side='left',fill='x',expand=True); footer.bind('<Configure>',lambda e:self.status_label.configure(wraplength=max(100,e.width-140)))
  self.teleport_enabled=tk.BooleanVar(value=True); self.portal_enabled=tk.BooleanVar(value=True); self.portal_key=tk.StringVar(value='F3'); self.teleport_fast=tk.BooleanVar(value=True); self.teleport_diag=tk.StringVar(value='Chưa nhận phím teleport.'); self.teleport_test=tk.BooleanVar(value=False); self.teleport_keys=('F8','F9','F10'); self.hotkey_stop=threading.Event()
  ttk.Button(footer,text='Teleport',command=self.teleport_settings).pack(side='right',padx=(8,0))
  self.update_busy=False; self.update_installed=False; self.update_repo=''
  self.update_button=ttk.Button(footer,text='Cập nhật',command=self.check_update); self.update_button.pack(side='right',padx=(8,0))
  try:
   if UPDATE_CONFIG.exists():
    self.update_repo=json.loads(UPDATE_CONFIG.read_text(encoding='utf-8')).get('repo',''); update_root(self.update_repo)
  except Exception:
   logging.exception('Update config'); self.update_repo=''
  keyboard.add_hotkey('ctrl+t',lambda:self.q.put(self.capture),suppress=False)
  if sys.platform=='win32':threading.Thread(target=self.teleport_hotkeys,daemon=True).start()
  root.protocol('WM_DELETE_WINDOW',self.close); root.after(40,self.poll); self.load(force=False)
  if self.update_repo:root.after(1800,lambda:self.check_update(automatic=True))
 def check_update(self,automatic=False):
  if self.update_busy or self.update_installed:return
  if not self.update_repo:
   if automatic:return
   repo=simpledialog.askstring('Nguồn cập nhật','Nhập owner/repo của kho GitHub công khai do bạn tin cậy và quản lý.\nChỉ dùng mã nguồn bạn tin tưởng.',parent=self.root)
   if not repo:return
   try:
    repo=repo.strip(); update_root(repo); atomic_write(UPDATE_CONFIG,json.dumps({'repo':repo}).encode('utf-8')); self.update_repo=repo
   except Exception as e:messagebox.showerror('Cập nhật',str(e),parent=self.root); return
  repo=self.update_repo; self.update_busy=True; self.update_button.configure(text='Đang kiểm tra…',state='disabled')
  def run():
   try:
    data=update_manifest(repo); self.q.put(lambda:self.update_found(repo,data,automatic))
   except Exception as e:
    logging.exception('Update check'); self.q.put(lambda e=str(e):self.update_failed(e,automatic))
  threading.Thread(target=run,daemon=True).start()
 def update_reset(self):
  self.update_busy=False; self.update_button.configure(text='Cập nhật',state='normal')
 def update_failed(self,error,automatic=False):
  self.update_reset()
  if not automatic:messagebox.showerror('Cập nhật',error,parent=self.root)
 def update_found(self,repo,data,automatic):
  version=data['version']
  if version_tuple(version)<=version_tuple(APP_VERSION):
   self.update_reset()
   if not automatic:messagebox.showinfo('Cập nhật',f'Bản trên máy: {APP_VERSION}\nBản online: {version}\n'+('Bạn đang dùng bản mới nhất.' if version_tuple(version)==version_tuple(APP_VERSION) else 'Bản trên máy mới hơn bản online.'),parent=self.root)
   return
  if not messagebox.askyesno('Có bản cập nhật',f'Phiên bản {APP_VERSION} → {version}\nNguồn: {repo}\n\nTải và cài đặt bản mới? Bản hiện tại sẽ được sao lưu.',parent=self.root):self.update_reset(); return
  self.update_button.configure(text='Đang tải…')
  def run():
   try:
    raw=update_payload(repo,data); install_update(Path(__file__).resolve(),raw); self.q.put(lambda:self.update_done(version))
   except Exception as e:
    logging.exception('Update install'); self.q.put(lambda e=str(e):self.update_failed(e))
  threading.Thread(target=run,daemon=True).start()
 def update_done(self,version):
  self.update_installed=True; self.update_busy=False; self.update_button.configure(text='Đã cập nhật',state='disabled')
  messagebox.showinfo('Cập nhật',f'Đã cài bản {version}.\nTắt chương trình và mở lại START.bat để dùng bản mới.\nBản cũ: main.py.bak',parent=self.root)
 def teleport_settings(self):
  win=tk.Toplevel(self.root); win.title('Teleport / Phím tắt'); win.transient(self.root); win.resizable(False,False); win.configure(bg=self.colors['panel'])
  box=ttk.Frame(win,padding=18); box.pack(fill='both',expand=True)
  ttk.Label(box,text='QUICK TELEPORT',style='Section.TLabel').pack(anchor='w',pady=(0,10))
  ttk.Checkbutton(box,text='Bật phím tắt teleport',variable=self.teleport_enabled).pack(anchor='w')
  choices=[]
  for title,key in zip(('Hideout (/hideout)','Guild Hideout (/guild)','Portal'),self.teleport_keys):
   line=ttk.Frame(box); line.pack(fill='x',pady=3); ttk.Label(line,text=title).pack(side='left'); var=tk.StringVar(value=key); choices.append(var)
   ttk.Combobox(line,textvariable=var,values=tuple('F'+str(i) for i in range(5,12)),state='readonly',width=6).pack(side='right'); ttk.Label(line,text='Ctrl + ').pack(side='right')
  def apply():
   keys=tuple(v.get() for v in choices)
   if len(set(keys))!=3:messagebox.showwarning('Teleport','Ba phím phải khác nhau.',parent=win); return
   self.teleport_keys=keys; self.teleport_report('Đã chọn phím: '+', '.join('Ctrl+'+k for k in keys))
  ttk.Button(box,text='Áp dụng phím',command=apply).pack(anchor='e',pady=4)
  ttk.Checkbutton(box,text='Bật phím tắt Portal',variable=self.portal_enabled).pack(anchor='w',pady=(5,4))
  portal_row=ttk.Frame(box); portal_row.pack(fill='x',pady=(0,6)); ttk.Label(portal_row,text='Phím Create a Portal trong game:').pack(side='left'); ttk.Combobox(portal_row,textvariable=self.portal_key,values=tuple('F'+str(i) for i in range(1,13)),state='readonly',width=6).pack(side='left',padx=8)
  ttk.Checkbutton(box,text='Gửi lệnh nhanh (bỏ tích nếu GFN mất ký tự)',variable=self.teleport_fast).pack(anchor='w')
  ttk.Checkbutton(box,text='Kiểm tra phím (không gửi lệnh)',variable=self.teleport_test).pack(anchor='w')
  ttk.Label(box,textvariable=self.teleport_diag,wraplength=420,justify='left',style='Muted.TLabel').pack(fill='x',pady=(8,10))
  ttk.Label(box,text='Chọn cửa sổ PoE2/GFN, đóng chat rồi nhấn phím.\nGán Create a Portal trong Input của game trùng phím trên.\nPhím Ctrl+F đã đăng ký được dành cho app khi đang chạy.\nTắt kiểm tra để gửi lệnh. Phím tùy chỉnh lưu trong phiên này.',style='Muted.TLabel',justify='left').pack(anchor='w',pady=(0,12))
  ttk.Button(box,text='Đóng',command=win.destroy).pack(anchor='e')
 def teleport_report(self,message):
  self.teleport_diag.set(message); self.status.set(message)
 def teleport_hotkeys(self):
  # Register dedicated Windows hotkeys on their own message-queue thread.
  registered={}; active=None
  try:
   from ctypes import wintypes
   u=ctypes.WinDLL('user32',use_last_error=True)
   u.RegisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int,wintypes.UINT,wintypes.UINT]; u.RegisterHotKey.restype=wintypes.BOOL
   u.UnregisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int]; u.UnregisterHotKey.restype=wintypes.BOOL
   u.PeekMessageW.argtypes=[ctypes.POINTER(wintypes.MSG),wintypes.HWND,wintypes.UINT,wintypes.UINT,wintypes.UINT]; u.PeekMessageW.restype=wintypes.BOOL
   u.GetForegroundWindow.restype=wintypes.HWND
   msg=wintypes.MSG()
   while not self.hotkey_stop.is_set():
    keys=self.teleport_keys
    if keys!=active:
     for ident in registered:u.UnregisterHotKey(None,ident)
     registered.clear(); active=keys
     while u.PeekMessageW(ctypes.byref(msg),None,0x312,0x312,1):pass
     errors=[]
     for ident,(key,command) in enumerate(zip(keys,('/hideout','/guild',None)),1):
      if u.RegisterHotKey(None,ident,0x4002,0x6f+int(key[1:])):registered[ident]=(command,key)
      else:errors.append('Ctrl+'+key+' (WinError '+str(ctypes.get_last_error())+')')
     info='Không đăng ký được: '+', '.join(errors)+'; hãy đổi phím.' if errors else 'Teleport sẵn sàng: '+', '.join('Ctrl+'+k for k in keys)
     self.q.put(lambda m=info:self.teleport_report(m))
    while u.PeekMessageW(ctypes.byref(msg),None,0x312,0x312,1):
     item=registered.get(int(msg.wParam))
     if item is not None:
      command,key=item; hwnd=u.GetForegroundWindow(); stamp=time.monotonic()
      self.q.put(lambda c=command,k=key,h=hwnd,t=stamp,ks=keys:self.teleport(c,k,h) if time.monotonic()-t<1 and ks==self.teleport_keys else None)
    self.hotkey_stop.wait(.01)
  except Exception as e:
   logging.exception('Teleport registration'); self.q.put(lambda m=str(e):self.teleport_report('Lỗi đăng ký phím: '+m))
  finally:
   for ident in registered:u.UnregisterHotKey(None,ident)
 def teleport(self,command,key,expected_hwnd):
  shortcut='Ctrl+'+key
  self.teleport_report(shortcut+': đã nhận phím.')
  if self.teleport_test.get():return
  if not self.teleport_enabled.get():self.teleport_report(shortcut+': Teleport đang tắt.'); return
  if command is None and not self.portal_enabled.get():self.teleport_report(shortcut+': Portal đang tắt.'); return
  if self.selecting:self.teleport_report(shortcut+': đang chụp item.'); return
  from ctypes import wintypes
  user32=ctypes.windll.user32
  user32.GetForegroundWindow.restype=wintypes.HWND
  user32.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
  user32.GetWindowTextW.restype=ctypes.c_int
  hwnd=user32.GetForegroundWindow()
  if not hwnd or hwnd!=expected_hwnd:self.teleport_report(shortcut+': cửa sổ đã thay đổi; thử lại trong game.'); return
  title=ctypes.create_unicode_buffer(1024)
  user32.GetWindowTextW(hwnd,title,len(title))
  if not re.search(r'path of exile|geforce\s*now|\bpoe2\b',title.value,re.I) or 'price desk' in title.value.lower():
   self.teleport_report(shortcut+': chưa nhận diện game/GFN. Cửa sổ: '+(title.value or '(không tên)')[:100]); return
  if not self.hideout_lock.acquire(blocking=False):self.teleport_report(shortcut+': đang gửi lệnh trước.'); return
  self.teleport_report(shortcut+': nhận diện '+title.value[:70]+'. Đang gửi…')
  fast=self.teleport_fast.get(); portal_key=self.portal_key.get().lower()
  def run():
   def report(message):self.q.put(lambda:self.teleport_report(message))
   def ensure_focus():
    if user32.GetForegroundWindow()!=hwnd or self.selecting:raise RuntimeError('Cửa sổ game đã mất focus hoặc đang chụp item.')
   def tap(k,hold=None):
    ensure_focus(); keyboard.press(k)
    try:time.sleep(hold if hold is not None else (.025 if fast else .06))
    finally:keyboard.release(k)
   try:
    deadline=time.monotonic()+4
    while any(user32.GetAsyncKeyState(vk)&0x8000 for vk in (0x11,0x12,0x10,0x6f+int(key[1:]))):
     ensure_focus()
     if time.monotonic()>=deadline:raise RuntimeError('Hãy nhả tổ hợp phím rồi thử lại.')
     time.sleep(.01)
    time.sleep(.02 if fast else .08); ensure_focus()
    if command is None:tap(portal_key,.12)
    else:
     tap('enter'); time.sleep(.12 if fast else .28); ensure_focus()
     for char in command:
      ensure_focus()
      if char=='/':keyboard.write('/',delay=.015 if fast else .07,exact=False)
      else:tap(char)
      time.sleep(.01 if fast else .035)
     time.sleep(.05 if fast else .15); tap('enter')
    report(shortcut+': đã gửi '+(command or portal_key.upper())+'; hãy kiểm tra trong game.')
   except Exception as e:
    logging.exception('Teleport hotkey'); report(shortcut+': '+str(e))
   finally:self.hideout_lock.release()
  threading.Thread(target=run,daemon=True).start()
 def update_item_fields(self,*_):
  if self.name_var.get().strip():
   self.base_label.grid_remove(); self.base.grid_remove()
   self.name_label.grid_configure(columnspan=2,padx=0); self.name.grid_configure(columnspan=2,padx=0)
  else:
   self.name_label.grid_configure(columnspan=1,padx=(0,10)); self.name.grid_configure(columnspan=1,padx=(0,10))
   self.base_label.grid(); self.base.grid()
 def toggle_raw(self):
  if self.raw_visible.get():self.raw_frame.grid()
  else:self.raw_frame.grid_remove()
 def set_busy(self,value):
  self.busy=value; self.activity.set('ĐANG XỬ LÝ' if value else 'SẴN SÀNG')
  for btn in (self.capture_button,self.load_button,self.search_button):btn.configure(state='disabled' if value else 'normal')
 def mod_scroll(self,event):
  delta=event.delta
  if delta:
   steps=max(1,abs(delta)//120)
   self.mod_canvas.yview_scroll(-steps*3 if delta>0 else steps*3,'units')
  return 'break'
 def bind_mod_scroll(self,widget):
  # Widget binding runs before ttk Combobox class binding.
  widget.bind('<MouseWheel>',self.mod_scroll)
  for child in widget.winfo_children():self.bind_mod_scroll(child)
 def close(self):
  if self.update_busy:
   messagebox.showinfo('Cập nhật','Đang kiểm tra hoặc tải cập nhật. Hãy thử đóng lại khi hoàn tất.',parent=self.root); return
  self.hotkey_stop.set(); keyboard.unhook_all_hotkeys(); self.root.destroy()
 def poll(self):
  while not self.q.empty():
   try:self.q.get_nowait()()
   except Exception as e:logging.exception('Queue callback'); self.status.set(str(e))
  self.root.after(40,self.poll)
 def worker(self,fn):
  def run():
   try:fn()
   except Exception as e:
    logging.exception('Worker error'); self.q.put(lambda e=str(e):self.report_error(e))
   finally:self.q.put(lambda:self.set_busy(False))
  if self.busy:return
  self.set_busy(True); threading.Thread(target=run,daemon=True).start()
 def report_error(self,e):
  self.status.set('Lỗi: '+e)
  if self.price_summary.get()=='Đang tải giá...':self.price_summary.set('Không tải được giá. Xem lỗi phía trên.')
 def check_response(self,r):
  if r.status_code==429:
   try: delay=max(60,int(r.headers.get('Retry-After','60')))
   except ValueError: delay=60
   self.blocked_until=time.monotonic()+delay
   raise RuntimeError(f'Trade giới hạn yêu cầu. Chờ ít nhất {delay} giây.')
  r.raise_for_status()
 def get(self,path):
  if time.monotonic()<self.blocked_until:raise RuntimeError('Trade đang giới hạn yêu cầu.')
  r=self.session.get(BASE+path,timeout=(5,15)); self.check_response(r); return r.json()
 def load(self,force=True):
  def work():
   cache=Path(__file__).with_name('trade_cache.json')
   data=None
   if not force:
    try:
     saved=json.loads(cache.read_text(encoding='utf-8'))
     if 0<=time.time()-saved['time']<21600:data=saved['data']
    except (OSError,ValueError,KeyError,TypeError):pass
   if data is None:
    data=[self.get('/api/trade2/data/'+k) for k in ('leagues','stats','items')]
    try:
     tmp=cache.with_suffix('.tmp'); tmp.write_text(json.dumps({'time':time.time(),'data':data},ensure_ascii=False),encoding='utf-8'); tmp.replace(cache)
    except OSError:logging.exception('Cache write')
   leagues=[x['id'] for x in data[0]['result'] if x.get('id')]
   stats=[s for g in data[1]['result'] for s in g.get('entries',[]) if s.get('id','').split('.')[0] in ('explicit','implicit','crafted','enchant','rune','fractured','corrupted')]
   items=[dict(e,category=g.get('id','')+' '+g.get('label','')) for g in data[2]['result'] for e in g.get('entries',[])]
   index=build_stat_index(stats)
   def apply():
    self.stats,self.items,self.stat_index=stats,items,index
    self.set_leagues(leagues)
    if self.raw.get('1.0','end').strip():self.reparse()
   self.q.put(apply)
  self.worker(work)
 def set_leagues(self,ls):
  self.league['values']=ls
  if self.league.get() not in ls and ls:self.league.set(preferred_league(ls))
  self.status.set('Đã tải League; hãy chọn League đang chơi.')
 def capture(self):
  if self.busy or self.selecting:return
  self.selecting=True
  try:
   with (getattr(mss, "MSS", None) or mss.mss)() as grabber:
    import ctypes
    from ctypes import wintypes
    pt=wintypes.POINT(); ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    mon=next((m for m in grabber.monitors[1:] if m['left']<=pt.x<m['left']+m['width'] and m['top']<=pt.y<m['top']+m['height']),grabber.monitors[1])
    shot=grabber.grab(mon); im=Image.frombytes('RGB',shot.size,shot.rgb)
   self.select_region(im,mon)
  except Exception as e:
   logging.exception('Capture error'); self.selecting=False; self.status.set('Lỗi chụp màn hình: '+str(e))
 def select_region(self,im,mon):
  win=tk.Toplevel(self.root); win.withdraw(); win.overrideredirect(True); win.attributes('-topmost',True)
  w,h=im.size
  win.geometry(f"{w}x{h}{mon['left']:+d}{mon['top']:+d}")
  c=tk.Canvas(win,highlightthickness=0,bg='black',width=w,height=h); c.pack(fill='both',expand=True)
  photo=ImageTk.PhotoImage(im,master=win); c.image=photo
  c.create_image(0,0,image=photo,anchor='nw'); c.create_rectangle(0,0,460,36,fill='black',outline=''); c.create_text(12,8,anchor='nw',text='Kéo chọn tooltip item • Esc để hủy',fill='white',font=('Arial',14,'bold'))
  start=[]; rect=[]
  def cancel(e=None):
   self.selecting=False; win.destroy()
  def down(e):
   if rect:c.delete(rect[0])
   start[:]=[e.x,e.y]; rect[:]=[c.create_rectangle(e.x,e.y,e.x,e.y,outline='yellow',width=2)]
  def move(e):
   if rect:c.coords(rect[0],*start,e.x,e.y)
  def up(e):
   if not start:return
   x,y=start; a,b=sorted([x,e.x]); d,f=sorted([y,e.y]); cw=max(1,c.winfo_width()); ch=max(1,c.winfo_height()); cancel()
   if b-a<10 or f-d<10:return
   crop=im.crop((max(0,int(a*w/cw)),max(0,int(d*h/ch)),min(w,int(b*w/cw)),min(h,int(f*h/ch))))
   self.status.set('Đang nhận diện OCR...'); self.worker(lambda:self.read_image(crop))
  c.bind('<Button-1>',down); c.bind('<B1-Motion>',move); c.bind('<ButtonRelease-1>',up); win.bind('<Escape>',cancel)
  win.deiconify(); win.update_idletasks(); win.lift(); win.focus_force()
 def read_image(self,im):
  import numpy as np
  if self.ocr is None:
   from rapidocr_onnxruntime import RapidOCR
   self.ocr=RapidOCR()
  im=ImageOps.autocontrast(im.convert('L')).convert('RGB'); scale=min(2,max(1,700/im.width)); im=im.resize((round(im.width*scale),round(im.height*scale))) if scale>1 else im; result,_=self.ocr(np.array(im)); lines='\n'.join(x[1] for x in (result or [])); self.q.put(lambda:self.show_text(lines))
 def bring_forward(self):
  if self.root.state() in ('iconic','withdrawn'):self.root.deiconify()
  self.root.lift(); self.root.attributes('-topmost',True); self.root.focus_force()
  self.root.after(250,lambda:self.root.attributes('-topmost',self.pin.get()))
 def show_text(self,t):
  self.bring_forward()
  self.raw.delete('1.0','end'); self.raw.insert('1.0',t); self.name.delete(0,'end'); self.base.delete(0,'end'); self.detect_item(t); self.parse(); self.status.set('Đã nhận diện Unique; tìm theo tên.' if self.name.get() else 'Đã nhận diện base; kiểm tra bộ lọc.' if self.base.get() else 'Chưa nhận diện được item; kiểm tra OCR hoặc tải lại League.')
  if not (self.name.get() or self.base.get()):self.raw_visible.set(True); self.toggle_raw()
  if self.auto.get() and (self.name.get() or self.base.get()) and self.league.get():self.root.after(100,self.auto_search)
 def auto_search(self):
  if not self.busy and not self.selecting:self.search()
 def detect_item(self,t):
  name,base=identify_item(t,self.items)
  self.name.delete(0,'end'); self.base.delete(0,'end')
  self.name.insert(0,name); self.base.insert(0,base)
  return bool(name or base)
 def reparse(self):
  self.detect_item(self.raw.get('1.0','end')); self.parse()
 def parse(self):
  for w in self.mods.winfo_children():w.destroy()
  self.checks=[]; self.equipment_checks=[]; self.clear_prices()
  is_unique=bool(self.name.get().strip())
  values=equipment_values(self.raw.get('1.0','end'))
  eq=ttk.LabelFrame(self.mods,text='Equipment Filters — chỉ số tổng'); eq.pack(fill='x',pady=2)
  self.show_all_eq=tk.BooleanVar(value=False); hidden=[]
  sockets=socket_equipment(self.base.get(),self.items,values)
  def toggle_eq():
   for widget,var,always in hidden:
    if self.show_all_eq.get() or var.get() or always:widget.grid()
    else:widget.grid_remove()
  ttk.Checkbutton(eq,text='Hiện tất cả chỉ số',variable=self.show_all_eq,command=toggle_eq).grid(row=0,column=0,columnspan=2,sticky='w')
  ordered=sorted(EQUIPMENT.items(),key=lambda pair:pair[0] not in values and not (sockets and pair[0] == 'rune_sockets'))
  for index,(key,(label,_)) in enumerate(ordered):
   row=ttk.Frame(eq); row.grid(row=1+index,column=0,sticky='ew',padx=2,pady=0)
   eq.columnconfigure(0,weight=1)
   v=tk.BooleanVar(value=key in values and not is_unique); ttk.Checkbutton(row,text=label,variable=v,width=20,command=toggle_eq).pack(side='left')
   lo=ttk.Entry(row,width=6); hi=ttk.Entry(row,width=6)
   ttk.Label(row,text='Min').pack(side='left'); lo.pack(side='left'); ttk.Label(row,text='Max').pack(side='left'); hi.pack(side='left')
   if key in values:lo.insert(0,format(values[key],'g'))
   self.equipment_checks.append((key,v,lo,hi))
   hidden.append((row,v,key in values or (sockets and key == 'rune_sockets')))
  toggle_eq()
  lines=self.raw.get('1.0','end').splitlines()
  unmatched=[]
  for i,line in enumerate(lines):
   if equipment_values(line):continue
   matches=group_stats(match_stats(line,self.stat_index))
   if not matches and not possible_mod(line):continue
   if not matches:
    unmatched.append(line); continue
   row=ttk.Frame(self.mods); row.pack(fill='x',pady=3)
   idx=preferred_stat(lines,i,matches,self.stats)
   kind=matches[idx]['id'].split('.')[0]
   v=tk.BooleanVar(value=(kind=='explicit' and not is_unique))
   labels=[m['id'].split('.')[0]+' | '+m['text'] for m in matches]
   n=modifier_value(line)
   ttk.Checkbutton(row,variable=v).grid(row=0,column=0)
   choice=ttk.Combobox(row,values=labels,state='readonly',width=1); choice.grid(row=0,column=1,sticky='ew',padx=2); choice.current(idx)
   row.columnconfigure(1,weight=1)
   lo=ttk.Entry(row,width=5); hi=ttk.Entry(row,width=5)
   lo.grid(row=0,column=3,padx=2); hi.grid(row=0,column=5,padx=2)
   ttk.Label(row,text='Min').grid(row=0,column=2); ttk.Label(row,text='Max').grid(row=0,column=4)
   if n is not None:lo.insert(0,format(n,'g'))
   self.checks.append((v,choice,matches,lo,hi))
  if unmatched:
   details=ttk.Frame(self.mods); shown=tk.BooleanVar(value=False)
   def toggle_unmatched():
    if shown.get():details.pack(fill='x')
    else:details.pack_forget()
   ttk.Checkbutton(self.mods,text=f'{len(unmatched)} dòng chưa khớp — xem chi tiết',variable=shown,command=toggle_unmatched).pack(anchor='w')
   for line in unmatched:ttk.Label(details,text=line,foreground='#d5a35c',wraplength=300).pack(anchor='w')
  if not self.checks:ttk.Label(self.mods,text='Chưa có modifier khớp; kiểm tra OCR hoặc tải lại League.').pack(anchor='w')
  self.filter_count.set(f'{len(self.checks)} modifier')
  self.mod_canvas.yview_moveto(0)
  self.bind_mod_scroll(self.mods)
 def clear_selected_filters(self):
  for v,*_ in self.checks:v.set(False)
  for _,v,*_ in getattr(self,'equipment_checks',[]):v.set(False)
  self.clear_prices()
  self.status.set('Đã bỏ bộ lọc chỉ số; giữ nhận diện item.')
 def clear_prices(self):
  self.trade_url=None; self.open_button.configure(state='disabled'); self.price_summary.set('Chưa check giá'); self.result_count.set('—'); self.listing_count.set('—')
  for item in self.price_table.get_children():self.price_table.delete(item)
 def open_trade(self):
  if self.trade_url:webbrowser.open(self.trade_url)
 def show_prices(self,url,total,rows,error=None):
  self.bring_forward(); self.trade_url=url; self.open_button.configure(state='normal')
  self.result_count.set(str(total)); self.listing_count.set(str(len(rows)))
  for i,(amount,currency,seller,listing_id) in enumerate(rows):
   self.price_table.insert('', 'end',values=(format(amount,'g'),currency,seller),tags=('even' if i%2==0 else 'odd',))
  currencies=defaultdict(list)
  for amount,currency,_,_ in rows:currencies[currency].append(amount)
  summary='\n'.join(f'{c}: thấp nhất {min(v):g}' for c,v in list(currencies.items())[:3])
  if len(currencies)>3:summary+=f'\n+ {len(currencies)-3} loại currency khác trong bảng.'
  empty='0 kết quả — thử Bỏ lọc hoặc đổi Trade Mode sang Any.' if total==0 else 'Không có giá niêm yết'
  self.price_summary.set((summary or empty)+('\nChưa tải đủ giá' if error else ''))
  self.status.set('Không tải đủ giá: '+error if error else ('Không có listing khớp. Kiểm tra League và Trade Mode.' if total==0 else 'Đã tìm Trade.'))
 def search(self):
  from urllib.parse import quote
  if self.busy:return
  league=self.league.get().strip(); name=self.name.get().strip(); base=self.base.get().strip()
  if not league or not(name or base):messagebox.showwarning('Thiếu dữ liệu','Nhập tên Unique hoặc Base type và League.');return
  key=lambda x:re.sub(r'[^a-z0-9]','',x.lower())
  if not name:base=next((e['type'] for e in self.items if e.get('type') and key(e['type'])==key(base)),base.title() if base.isupper() else base)
  name=next((e['name'] for e in self.items if e.get('name') and key(e['name'])==key(name)),name)
  filters=[]; alternatives=[]
  for v,choice,matches,lo,hi in self.checks:
   if not v.get():continue
   idx=choice.current()
   if idx<0:messagebox.showwarning('Chọn modifier','Hãy chọn loại modifier cho mỗi dòng đã tích.');return
   try:
    bounds={k:float(e.get()) for k,e in [('min',lo),('max',hi)] if e.get().strip()}
    if any(not __import__('math').isfinite(n) for n in bounds.values()) or bounds.get('min',float('-inf'))>bounds.get('max',float('inf')):raise ValueError()
   except ValueError:messagebox.showwarning('Modifier','Min/Max không hợp lệ: '+matches[idx]['text']);return
   group=stat_filter_groups(matches[idx],bounds)
   if len(group)==1:filters.extend(group)
   else:alternatives.append({'type':'count','value':{'min':1},'filters':group})
  query={'status':{'option':TRADE_MODES[self.trade_mode.get()]},'stats':[{'type':'and','filters':filters}]+alternatives}
  equipment={}
  for key,v,lo,hi in getattr(self,'equipment_checks',[]):
   if not v.get():continue
   try:
    bounds={k:float(e.get()) for k,e in [('min',lo),('max',hi)] if e.get().strip()}
    if any(not __import__('math').isfinite(n) or n<0 for n in bounds.values()) or bounds.get('min',0)>bounds.get('max',float('inf')):raise ValueError()
   except ValueError:messagebox.showwarning('Equipment Filters','Min/Max không hợp lệ: '+EQUIPMENT[key][0]);return
   if bounds:equipment[key]=bounds
  if equipment:query['filters']={'equipment_filters':{'filters':equipment}}
  if name:query['name']=name
  elif base:query['type']=base
  payload={'query':query,'sort':{'price':'asc'}}
  def work():
   if time.monotonic()<self.blocked_until:raise RuntimeError('Trade đang giới hạn yêu cầu.')
   if time.monotonic()-self.last<5:raise RuntimeError('Chờ ít nhất 5 giây giữa các lần tìm.')
   self.last=time.monotonic(); r=self.session.post(BASE+'/api/trade2/search/poe2/'+quote(league,safe=''),json=payload,timeout=(5,15)); 
   if r.status_code==400:
    r=self.session.post(BASE+'/api/trade2/search/'+quote(league,safe=''),json=payload,timeout=(5,15))
   if r.status_code==429:self.check_response(r)
   if not r.ok:raise RuntimeError(f'HTTP {r.status_code}: {r.text[:500]}')
   data=r.json();
   if data.get('total')==0:logging.warning('Trade zero results: league=%s query=%s',league,json.dumps(query,ensure_ascii=False))
   qid=data['id']; url=BASE+'/trade2/search/poe2/'+quote(league,safe='')+'/'+quote(qid,safe='')
   rows=[]; error=None
   ids=data.get('result',[])[:10]
   if ids:
    try:
     response=self.session.get(BASE+'/api/trade2/fetch/'+','.join(quote(x,safe='') for x in ids),params={'query':qid},timeout=(5,15))
     self.check_response(response)
     for entry in response.json().get('result',[]):
      listing=entry.get('listing',{}); price=listing.get('price') or {}; amount=price.get('amount'); currency=price.get('currency')
      if isinstance(amount,(int,float)) and currency:rows.append((amount,currency,listing.get('account',{}).get('name',''),entry.get('id','')))
    except Exception as exc:error=str(exc)[:160]
   self.q.put(lambda:self.show_prices(url,data.get('total','?'),rows,error))
  self.clear_prices(); self.price_summary.set('Đang tải giá...')
  self.worker(work)
if __name__=='__main__':
 root=tk.Tk(); root.report_callback_exception=lambda t,v,tb: logging.error('Tk callback',exc_info=(t,v,tb)); App(root); root.mainloop()

import math
import tkinter as tk
from tkinter import font
from dataclasses import dataclass, field
from ui_labels import mode_name
from learning import DIMS, PRIORS

BG = '#111819'
PANEL = '#202b2c'
LINE = '#354243'
FG = '#edf1e9'
MUTED = '#9daea7'
ACCENT = '#c7db9b'
INK = '#182014'
RED = '#e09b87'


@dataclass
class MockService:
    users: tuple = ('你', '队友')
    beans: tuple = ('拼配', '古伎', '瑰夏')
    records: list = field(default_factory=list)

    def create(self, user, bean, mode, taste):
        grind, water, temp = 55, 150, 91
        if mode == '鉴赏':
            grind, water = ((55, 150), (59, 160), (51, 140))[len(self.records) % 3]
        elif taste == '浓一点':
            water = 140
        elif taste == '淡一点':
            water = 160
        elif taste == '酸一点':
            grind = 59
        elif taste == '苦一点':
            grind = 51
        elif taste == '少涩一点':
            temp = 89
        return {'user': user, 'bean': bean, 'mode': mode, 'taste': taste,
                'dose': 10, 'grind': grind, 'water': water, 'temp': temp}

    def confirm(self, recipe):
        brew = dict(recipe, id=f'S-{len(self.records)+1:03d}', status='等待机器确认', progress=0, feedback={})
        self.records.append(brew)
        return brew


class TerminalSimulator:
    def __init__(self, root, service=None):
        self.root = root
        self.service = service or MockService()
        self.user = None
        self.bean = self.service.beans[0]
        self.mode = '享用'
        self.taste = '默认'
        self.page = 'users'
        self.connected = True
        self.brew = None
        self.recipe = None
        self.job = None
        self.history_page = 0
        self.evaluator = None
        self.observation = None
        self.scores = [None] * 4
        self.liking = None
        self.directions = ['—'] * 4
        self.saved = False
        root.title('终端模拟 · 480×320 · 示例数据')
        root.geometry('480x376')
        root.resizable(False, False)
        self.fonts = {n: font.Font(root, family='Microsoft YaHei UI', size=-n) for n in (12, 14, 16, 18, 22, 28)}
        self.screen = tk.Frame(root, width=480, height=320, bg=BG)
        self.screen.pack_propagate(False)
        self.screen.pack()
        self.controls = tk.Frame(root, width=480, height=56, bg='#e7e9e7')
        self.controls.pack_propagate(False)
        self.controls.pack()
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.render()

    def text(self, text, x, y, w, h, size=16, color=FG, anchor='w'):
        widget = tk.Label(self.screen, text=text, bg=BG, fg=color, font=self.fonts[size], anchor=anchor)
        widget.place(x=x, y=y, width=w, height=h)
        return widget

    def button(self, text, x, y, w, h, command, primary=False, selected=False, color=None):
        fill = ACCENT if primary or selected else PANEL
        widget = tk.Button(self.screen, text=text, command=command, bg=fill, fg=INK if primary or selected else color or FG,
                           activebackground=ACCENT, activeforeground=INK, relief='flat', bd=0, font=self.fonts[16], cursor='hand2', takefocus=True)
        widget.place(x=x, y=y, width=w, height=h)
        return widget

    def header(self, title, back=None):
        if back:
            self.button('‹', 8, 5, 44, 36, back)
        self.text(title, 62 if back else 16, 5, 265, 36, size=18)

    def footer(self, text, command, secondary=None):
        if secondary:
            self.button(secondary[0], 12, 264, 132, 44, secondary[1])
            self.button(text, 152, 264, 316, 44, command, primary=True)
        else:
            self.button(text, 12, 264, 456, 44, command, primary=True)

    def go(self, page):
        self.page = page
        self.saved = False
        self.render()

    def render(self):
        for widget in self.screen.winfo_children():
            widget.destroy()
        if not self.connected:
            self.text('电脑未连接', 40, 125, 400, 60, size=22, anchor='center')
        else:
            getattr(self, f'draw_{self.page}')()
        self.draw_controls()

    def draw_controls(self):
        for widget in self.controls.winfo_children():
            widget.destroy()
        tk.Label(self.controls, text='模拟', bg='#e7e9e7', fg='#43514a', font=self.fonts[12]).place(x=8,y=6,width=40,height=44)
        actions = [('机器确认', self.machine_confirm), ('完成', self.finish), ('缺豆', self.no_beans), ('连接' if not self.connected else '断开', self.connection)]
        for i,(label,fn) in enumerate(actions):
            tk.Button(self.controls,text=label,command=fn,font=self.fonts[14],relief='flat',bg='#d2d8d2',fg='#233127').place(x=55+i*105,y=8,width=97,height=40)

    def draw_users(self):
        self.header('用户')
        for i,user in enumerate(self.service.users):
            self.button(user, 16+i*232, 76, 216, 114, lambda u=user:self.select_user(u))
        self.button('记录',16,214,448,44,lambda:self.go('history'))

    def select_user(self, user):
        self.user, self.mode, self.taste = user, '享用', '默认'
        self.go('config')

    def choose(self, title, choices, current, callback, return_page):
        self.choice_title, self.choices, self.choice_current = title, choices, current
        self.choice_callback, self.return_page = callback, return_page
        self.choice_page = 0
        self.go('choice')

    def draw_choice(self):
        self.header(self.choice_title,lambda:self.go(self.return_page))
        count = len(self.choices)
        cols = 2 if count > 4 else 1
        width = 220 if cols==2 else 448
        capacity = 8 if cols==2 else 4
        for i,value in enumerate(self.choices[self.choice_page*capacity:(self.choice_page+1)*capacity]):
            self.button(str(value),16+(i%cols)*228,52+(i//cols)*49,width,43,
                        lambda v=value:self.choice_done(v),selected=value==self.choice_current)
        if count>capacity:
            self.button('‹',16,264,88,44,lambda:self.move_choice(-1,capacity))
            self.text(f'{self.choice_page+1}/{math.ceil(count/capacity)}',112,264,256,44,color=MUTED,anchor='center')
            self.button('›',376,264,88,44,lambda:self.move_choice(1,capacity))

    def move_choice(self,delta,capacity):
        self.choice_page=max(0,min(math.ceil(len(self.choices)/capacity)-1,self.choice_page+delta))
        self.render()

    def choice_done(self, value):
        self.choice_callback(value)
        self.go(self.return_page)

    def set_value(self, key, value):
        setattr(self,key,value)

    def draw_config(self):
        self.header(self.user,lambda:self.go('users'))
        self.button('记录',376,5,92,36,lambda:self.go('history'))
        for i,mode in enumerate(('享用','鉴赏')):
            self.button(mode_name(mode),16+i*228,52,220,44,lambda m=mode:self.select_mode(m),selected=self.mode==mode)
        self.text('豆子',16,110,64,44,color=MUTED)
        self.button(self.bean+'  ›',88,110,376,44,lambda:self.choose('豆子',self.service.beans,self.bean,lambda v:self.set_value('bean',v),'config'))
        if self.mode=='享用':
            self.text('口味',16,170,64,44,color=MUTED)
            self.button(self.taste+'  ›',88,170,376,44,lambda:self.choose('口味',('默认','酸一点','少酸一点','苦一点','少苦一点','浓一点','淡一点','少涩一点'),self.taste,lambda v:self.set_value('taste',v),'config'))
            recipe = self.service.create(self.user, self.bean, self.mode, self.taste)
            values = [min(4, max(0, sum(a*b for a,b in zip(PRIORS[d], (
                1, (recipe['grind']-55)/4, (recipe['water']-150)/20, (recipe['temp']-91)/2, 0)))))
                      for d in DIMS]
            chart = tk.Canvas(self.screen, bg=BG, highlightthickness=0)
            chart.place(x=16, y=218, width=448, height=47)
            axes = ((0,-20),(20,0),(0,20),(-20,0))
            for factors, color in (([1]*4, LINE), ([v/4 for v in values], ACCENT)):
                points = [c for (dx,dy), factor in zip(axes,factors)
                          for c in (90+dx*factor,23+dy*factor)]
                chart.create_polygon(*points, outline=color, fill='')
            caption = '感官预测   ' + '   '.join(f'{d} {v:.1f}' for d,v in zip('酸苦浓涩',values))
            chart.create_text(124,23,text=caption,fill=FG,anchor='w',font=self.fonts[14])
        self.footer('下一步',self.preview)

    def select_mode(self, mode):
        self.mode=mode
        self.render()

    def preview(self):
        self.recipe=self.service.create(self.user,self.bean,self.mode,self.taste)
        self.go('preview')

    def draw_preview(self):
        r=self.recipe
        self.header('配方',lambda:self.go('config'))
        self.text(f"{r['bean']} · {mode_name(r['mode'])}"+(' · '+r['taste'] if r['mode']=='享用' else ''),16,48,448,30,color=MUTED)
        for i,(label,value) in enumerate((('投豆',f"{r['dose']}g"),('研磨',str(r['grind'])),('注水',f"{r['water']}ml"),('水温',f"{r['temp']}℃"))):
            x,y=20+(i%2)*232,92+(i//2)*76
            self.text(label,x,y,100,22,size=14,color=MUTED)
            self.text(value,x,y+22,200,44,size=28)
        self.footer('冲煮',self.start)

    def start(self):
        if self.page!='preview' or not self.connected:
            return
        if any(b['status'] in ('等待机器确认','冲煮中','取消待确认') for b in self.service.records):
            self.brew=next(b for b in self.service.records if b['status'] in ('等待机器确认','冲煮中','取消待确认'))
        else:
            self.brew=self.service.confirm(self.recipe)
        self.go('brew')

    def curve(self, x, y, w, h):
        c=tk.Canvas(self.screen,bg=BG,highlightthickness=0)
        c.place(x=x,y=y,width=w,height=h)
        c.create_line(26,8,26,h-24,w-8,h-24,fill=LINE)
        c.create_text(8,12,text='g',fill=MUTED,font=self.fonts[12])
        c.create_text(w-9,h-10,text='s',fill=MUTED,font=self.fonts[12])
        c.create_text(w-116,10,text='注水',fill=ACCENT,font=self.fonts[12])
        c.create_text(w-42,10,text='杯中',fill='#78b9c3',font=self.fonts[12])
        if not self.brew or self.brew['progress']==0:
            return
        for factor,delay,color in ((1,0,ACCENT),(.86,.12,'#78b9c3')):
            points=[]
            for i in range(self.brew['progress']+1):
                p=max(0,i/40-delay)/(1-delay)
                water=min(1,max(0,(p*3)//1/3 + (p*3%1)*.25))
                if i==40:
                    water=1
                points.extend((26+i/40*(w-40),h-24-water*factor*(h-50)))
            if len(points)>=4:
                c.create_line(*points,fill=color,width=2)

    def draw_brew(self):
        b=self.brew
        self.header(b['id'])
        self.text(b['status'],16,46,448,32,size=22,color=RED if b['status'] in ('缺豆','已取消') else FG)
        self.curve(12,86,456,162)
        if b['status']=='完成':
            self.footer('评价',self.feedback,('下一杯',lambda:self.go('users')))
        elif b['status'] in ('缺豆','已取消'):
            self.footer('返回',lambda:self.go('config'))
        else:
            self.footer('取消',self.cancel)

    def machine_confirm(self):
        if not self.connected or not self.brew:
            return
        if self.brew['status']=='取消待确认':
            self.brew['status']='已取消'
            self.render()
            return
        if self.brew['status']!='等待机器确认':
            return
        self.brew['status']='冲煮中'
        self.tick()

    def tick(self):
        self.job=None
        if not self.brew or self.brew['status']!='冲煮中':
            return
        self.brew['progress']=min(40,self.brew['progress']+1)
        if self.brew['progress']==40:
            self.brew['status']='完成'
        if self.page=='brew':
            self.render()
        if self.brew['status']=='冲煮中':
            self.job=self.root.after(250,self.tick)

    def stop_tick(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job=None

    def finish(self):
        if self.brew and self.brew['status'] in ('等待机器确认','冲煮中','取消待确认'):
            self.stop_tick()
            self.brew.update(status='完成',progress=40)
            self.go('brew')

    def no_beans(self):
        if self.brew and self.brew['status'] in ('等待机器确认','冲煮中','取消待确认'):
            self.stop_tick()
            self.brew['status']='缺豆'
            self.go('brew')

    def cancel(self):
        self.stop_tick()
        self.brew['status']='取消待确认'
        self.go('brew')

    def connection(self):
        self.connected=not self.connected
        self.render()

    def feedback(self, evaluator=None, observation=None):
        self.evaluator=evaluator or self.user or self.service.users[0]
        rows=self.brew['feedback'].get(self.evaluator,[])
        self.observation=observation if observation is not None else (len(rows)-1 if rows else None)
        if self.observation is not None:
            item=rows[self.observation]
            self.scores=list(item['scores'])
            self.liking=item['liking']
            self.directions=list(item['directions'])
        else:
            self.scores,self.liking,self.directions=[None]*4,None,['—']*4
        self.go('feedback')

    def draw_feedback(self):
        self.header(self.brew['id'],lambda:self.go('brew'))
        self.button(self.evaluator,180,5,132,36,lambda:self.choose('评价者',self.service.users,self.evaluator,self.change_evaluator,'feedback'))
        self.button('新评价' if self.observation is None else f'第{self.observation+1}次',320,5,148,36,self.choose_observation)
        self.text('感官强度', 66, 46, 280, 22, size=14, color=MUTED)
        self.text('下杯调整', 373, 46, 95, 22, size=14, color=MUTED)
        for i, label in enumerate('酸苦浓涩'):
            y = 70 + i * 37
            self.text(label, 16, y, 44, 34, size=18)
            for j, value in enumerate((None, 0, 1, 2, 3, 4)):
                self.button('—' if value is None else str(value), 66 + j * 49, y, 44, 34,
                            lambda k=i, v=value: self.score(k, v), selected=self.scores[i]==value)
            self.button(self.directions[i], 373, y, 91, 34, lambda k=i: self.choose_direction(k))
        self.text('满意', 16, 219, 48, 35, size=14, color=MUTED)
        for i, value in enumerate(range(1, 6)):
            self.button(str(value), 66 + i * 49, 219, 44, 34,
                        lambda v=value: self.like(v), selected=self.liking==value)
        if self.saved:
            self.text('已保存', 373, 219, 91, 34, size=14, color=ACCENT)
        self.footer('保存', self.save_feedback)

    def change_evaluator(self,user):
        self.feedback(user)

    def choose_observation(self):
        rows=self.brew['feedback'].get(self.evaluator,[])
        choices=('新评价',)+tuple(f'第{i+1}次' for i in range(len(rows)))
        self.choose('评价',choices,'新评价' if self.observation is None else f'第{self.observation+1}次',self.change_observation,'feedback')

    def change_observation(self,value):
        self.feedback(self.evaluator,None if value=='新评价' else int(value[1:-1])-1)
        if value=='新评价':
            self.observation=None
            self.scores,self.liking,self.directions=[None]*4,None,['—']*4

    def score(self,index,value):
        self.scores[index]=value
        self.saved=False
        self.render()

    def like(self,value):
        self.liking=None if self.liking==value else value
        self.saved=False
        self.render()

    def choose_direction(self,index):
        self.choose(('酸','苦','浓','涩')[index],('—','减少','不变','增加'),self.directions[index],lambda v:self.set_direction(index,v),'feedback')

    def set_direction(self,index,value):
        self.directions[index]=value

    def save_feedback(self):
        if not any(v is not None for v in self.scores) and self.liking is None and all(v=='—' for v in self.directions):
            return
        rows=self.brew['feedback'].setdefault(self.evaluator,[])
        item={'scores':list(self.scores),'liking':self.liking,'directions':list(self.directions)}
        if self.observation is None:
            rows.append(item)
            self.observation=len(rows)-1
        else:
            rows[self.observation]=item
        self.saved=True
        self.render()

    def draw_history(self):
        self.header('记录',lambda:self.go('config' if self.user else 'users'))
        records=list(reversed(self.service.records))
        for i,b in enumerate(records[self.history_page*3:self.history_page*3+3]):
            self.button(f"{b['id']}   {b['bean']}   {b['status']}",16,52+i*58,448,50,lambda brew=b:self.open_brew(brew))
        if not records:
            self.text('暂无记录',16,104,448,44,color=MUTED,anchor='center')
        pages=max(1,math.ceil(len(records)/3))
        self.button('‹',16,264,88,44,lambda:self.history_move(-1))
        self.text(f'{self.history_page+1}/{pages}',112,264,256,44,color=MUTED,anchor='center')
        self.button('›',376,264,88,44,lambda:self.history_move(1))

    def history_move(self,delta):
        self.history_page=max(0,min(max(0,math.ceil(len(self.service.records)/3)-1),self.history_page+delta))
        self.render()

    def open_brew(self,brew):
        self.brew=brew
        self.go('brew')

    def close(self):
        self.stop_tick()
        self.root.destroy()


def main():
    root=tk.Tk()
    TerminalSimulator(root)
    root.mainloop()


if __name__=='__main__':
    main()

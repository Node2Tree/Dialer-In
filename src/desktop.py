import tkinter as tk
from tkinter import ttk
from datetime import datetime
from core import STATUS, parse_recipe

BG='#090c0c'
PANEL='#101615'
LINE='#34413c'
TEXT='#e8eceb'
MUTED='#8b9992'
AMBER='#ff8c32'


def theme(root):
    root.configure(bg=BG)
    root.option_add('*TCombobox*Listbox.background',PANEL)
    root.option_add('*TCombobox*Listbox.foreground',TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground','#664126')
    s=ttk.Style(root);s.theme_use('clam')
    s.configure('.',background=BG,foreground=TEXT,font=('Microsoft YaHei UI',10),bordercolor=LINE,lightcolor=LINE,darkcolor=LINE,troughcolor=PANEL,focuscolor=AMBER)
    s.configure('TFrame',background=BG)
    s.configure('TLabel',padding=0)
    s.configure('Muted.TLabel',foreground=MUTED)
    s.configure('Title.TLabel',font=('Microsoft YaHei UI',20),foreground=TEXT)
    s.configure('TButton',background=PANEL,foreground=TEXT,padding=(14,9),borderwidth=1,relief='flat',focusthickness=1)
    s.map('TButton',background=[('pressed','#684327'),('active','#26322c')],foreground=[('disabled','#53605a')],bordercolor=[('focus',AMBER)])
    s.configure('Primary.TButton',background=AMBER,foreground=BG)
    s.map('Primary.TButton',background=[('pressed','#d57830'),('active','#ffaa63')],foreground=[('active',BG)])
    s.configure('TEntry',fieldbackground=PANEL,insertcolor=TEXT,padding=6)
    s.configure('TCombobox',fieldbackground=PANEL,background=PANEL,arrowcolor=AMBER,padding=6)
    s.map('TCombobox',fieldbackground=[('readonly',PANEL)],foreground=[('readonly',TEXT)],selectbackground=[('readonly',PANEL)],selectforeground=[('readonly',TEXT)])
    s.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=TEXT,rowheight=38,borderwidth=0)
    s.map('Treeview',background=[('selected','#533721')],foreground=[('selected',AMBER)])
    s.configure('Treeview.Heading',background=BG,foreground=MUTED,padding=(8,10),relief='flat')
    s.map('Treeview.Heading',background=[('active','#26322c')])
    s.configure('TNotebook',background=BG,borderwidth=0)
    s.layout('Workspace.TNotebook.Tab',[])
    s.configure('TScrollbar',background=LINE,arrowcolor=MUTED,borderwidth=0,width=9)
    s.configure('TPanedwindow',background=LINE)
    s.configure('TLabelframe',background=BG,bordercolor=LINE)
    s.configure('TLabelframe.Label',foreground=MUTED)
    import matplotlib as mpl
    mpl.rcParams.update({'figure.facecolor':BG,'axes.facecolor':BG,'axes.edgecolor':LINE,'axes.labelcolor':MUTED,'text.color':TEXT,'xtick.color':MUTED,'ytick.color':MUTED,'grid.color':LINE,'legend.facecolor':BG,'legend.edgecolor':LINE,'savefig.facecolor':BG})


class Desktop:
    def __init__(self,app):
        self.app=app;self.root=app.root;self.route='咖啡';self.job=None;self.signature=None
        theme(self.root)
        self.root.minsize(1200,760)
        self.root.geometry('1440x900')
        self.root.bind('<F11>',lambda e:self.fullscreen())
        self.root.bind('<Escape>',lambda e:self.fullscreen(False))
        header=tk.Frame(self.root,bg=BG,height=68,highlightbackground=LINE,highlightthickness=1)
        header.pack(fill='x');header.pack_propagate(False)
        logo=tk.Canvas(header,width=56,height=48,bg=BG,highlightthickness=0);logo.pack(side='left',padx=(18,10))
        logo.create_rectangle(8,8,43,39,outline=TEXT,width=2);logo.create_line(18,16,33,16,33,29,18,29,fill=AMBER,width=3);logo.create_line(4,43,48,43,fill=AMBER,width=2)
        tk.Label(header,text='DIALER-IN',bg=BG,fg=TEXT,font=('Consolas',22,'bold')).pack(side='left')
        self.heading=tk.Label(header,text='咖啡',bg=BG,fg=MUTED,font=('Microsoft YaHei UI',11));self.heading.pack(side='left',padx=36)
        for title,fn in [('×',app.close),('□',self.fullscreen),('−',self.minimize)]:
            tk.Button(header,text=title,command=fn,bg=BG,fg=MUTED,activebackground=PANEL,activeforeground=AMBER,relief='flat',bd=0,font=('Consolas',18),width=3).pack(side='right',fill='y')
        self.clock=tk.Label(header,bg=BG,fg=MUTED,font=('Consolas',11));self.clock.pack(side='right',padx=20)
        footer=tk.Frame(self.root,bg=BG,height=32,highlightbackground=LINE,highlightthickness=1);footer.pack(side='bottom',fill='x');footer.pack_propagate(False)
        self.machine=tk.Label(footer,bg=BG,fg=MUTED,font=('Microsoft YaHei UI',9));self.machine.pack(side='left',padx=18)
        self.usb=tk.Label(footer,bg=BG,fg=MUTED,font=('Microsoft YaHei UI',9));self.usb.pack(side='right',padx=18)
        middle=tk.Frame(self.root,bg=BG);middle.pack(fill='both',expand=True)
        sidebar=tk.Frame(middle,bg=BG,width=168,highlightbackground=LINE,highlightthickness=1);sidebar.pack(side='left',fill='y');sidebar.pack_propagate(False)
        self.nav={}
        for key in ('咖啡','冲煮记录','学习','配方','用户 / 豆','设备'):
            b=tk.Button(sidebar,text=key,anchor='w',command=lambda k=key:app.guard(lambda:self.open(k)),bg=BG,fg=MUTED,activebackground=PANEL,activeforeground=AMBER,relief='flat',bd=0,padx=22,pady=16,font=('Microsoft YaHei UI',12))
            b.pack(fill='x',pady=(12 if key=='咖啡' else 2,0));self.nav[key]=b
        tk.Button(sidebar,text='全屏 / 窗口',command=self.fullscreen,bg=BG,fg=MUTED,activebackground=PANEL,activeforeground=AMBER,relief='flat',bd=0,pady=16).pack(side='bottom',fill='x')
        self.workspace=ttk.Frame(middle,padding=20);self.workspace.pack(side='left',fill='both',expand=True)
        self.home=ttk.Frame(self.workspace)
        self.flow_host=ttk.Frame(self.home,padding=(0,0,22,0));self.flow_host.place(relx=0,rely=0,relwidth=.4,relheight=1)
        self.instrument=ttk.Frame(self.home);self.instrument.place(relx=.4,rely=0,relwidth=.6,relheight=1)
        self.connections=ttk.Frame(self.workspace,padding=24)
        self.learning_host=ttk.Frame(self.workspace)
        self.chart_host=ttk.Frame(self.workspace)
        self.panels=[self.home,self.connections,self.learning_host,self.chart_host]
        self.build_instrument()
        self.job=self.root.after(500,self.tick)

    def build_devices(self):
        p=self.connections
        row=ttk.Frame(p);row.pack(fill='x',pady=(40,16))
        ttk.Label(row,text='咖啡机',style='Title.TLabel').pack(side='left')
        row=ttk.Frame(p);row.pack(fill='x')
        self.machine_address=tk.StringVar(value=self.app.address.get())
        self.app.address.configure(textvariable=self.machine_address)
        self.device_box=ttk.Combobox(row,textvariable=self.machine_address,width=42);self.device_box.pack(side='left')
        self.device_box.bind('<<ComboboxSelected>>',lambda e:self.app.compact.address.set(self.machine_address.get()))
        ttk.Button(row,text='扫描',command=lambda:self.app.guard(self.app.scan)).pack(side='left',padx=12)

    def fullscreen(self,value=None):
        self.root.attributes('-fullscreen',not self.root.attributes('-fullscreen') if value is None else value)

    def minimize(self):
        self.fullscreen(False);self.root.iconify()

    def show(self,panel,key):
        for p in self.panels+[getattr(self.app,'management',self.home)]:p.pack_forget()
        panel.pack(fill='both',expand=True)
        self.route=key;self.heading.config(text=key)
        for name,b in self.nav.items():b.config(bg=PANEL if name==key else BG,fg=AMBER if name==key else MUTED)

    def open(self,key):
        if key=='咖啡':self.app.show_compact()
        elif key=='学习':self.app.open_learning()
        elif key=='设备':self.show(self.connections,key)
        else:
            self.show(self.app.management,key)
            self.app.tabs.select({'配方':self.app.recipe_tab,'冲煮记录':self.app.brew_tab,'用户 / 豆':self.app.people_tab}[key])

    def build_instrument(self):
        p=self.instrument
        title=ttk.Frame(p);title.pack(fill='x',pady=(0,18))
        ttk.Label(title,text='冲煮',style='Title.TLabel').pack(side='left')
        self.number=ttk.Label(title,style='Muted.TLabel',font=('Consolas',11));self.number.pack(side='right',pady=10)
        self.bean=ttk.Label(p,font=('Microsoft YaHei UI',16));self.bean.pack(anchor='w')
        self.brew_state=ttk.Label(p,foreground=AMBER);self.brew_state.pack(anchor='w',pady=(8,20))
        metrics=tk.Frame(p,bg=LINE);metrics.pack(fill='x')
        self.metrics=[]
        for label,unit in [('投豆','g'),('研磨',''),('注水','ml'),('水温','℃')]:
            card=tk.Frame(metrics,bg=PANEL);card.pack(side='left',fill='both',expand=True,padx=(0,1),pady=1)
            tk.Label(card,text=label,bg=PANEL,fg=MUTED,anchor='w').pack(fill='x',padx=14,pady=(14,6))
            value=tk.Label(card,text='—',bg=PANEL,fg=TEXT,font=('Consolas',25),anchor='w');value.pack(fill='x',padx=14)
            tk.Label(card,text=unit,bg=PANEL,fg=AMBER,anchor='e',font=('Consolas',10)).pack(fill='x',padx=14,pady=(0,12));self.metrics.append(value)
        legend=ttk.Frame(p);legend.pack(fill='x',pady=(20,4))
        ttk.Label(legend,text='注水',foreground=AMBER).pack(side='left')
        ttk.Label(legend,text='杯中咖啡').pack(side='left',padx=24)
        self.graph=tk.Canvas(p,bg=BG,highlightbackground=LINE,highlightthickness=1,height=200)
        self.graph.pack(fill='both',expand=True)
        self.graph.bind('<Configure>',lambda e:self.draw_graph())
        self.recent=ttk.Treeview(p,columns=('bean','state'),show='tree headings',height=3)
        self.recent.heading('#0',text='最近冲煮');self.recent.heading('bean',text='豆子');self.recent.heading('state',text='状态')
        self.recent.column('#0',width=165,stretch=False);self.recent.column('bean',width=160);self.recent.column('state',width=90,stretch=False)
        self.recent.pack(fill='x',pady=(18,0));self.recent.bind('<Double-1>',self.open_recent)
        self.samples=[]

    def open_recent(self,event=None):
        selected=self.recent.selection()
        if not selected:return
        self.app.compact.brew=selected[0];self.app.compact.monitor()

    def draw_graph(self):
        c=self.graph;c.delete('all');w,h=c.winfo_width(),c.winfo_height()
        if w<80 or h<60:return
        x0,y0=48,h-28
        for i in range(6):
            x=x0+(w-x0-20)*i/5;y=18+(y0-18)*i/5
            c.create_line(x,18,x,y0,fill='#202c26');c.create_line(x0,y,w-20,y,fill='#202c26')
        if not self.samples:
            c.create_text(w/2,h/2,text='无遥测记录',fill=MUTED,font=('Microsoft YaHei UI',10));return
        xmax=max(1,max(r['elapsed'] for r in self.samples));ymax=max(10,max((r[k] or 0) for r in self.samples for k in ('water_g','coffee_g')))
        for i in range(6):
            c.create_text(38,18+(y0-18)*i/5,text=f'{ymax*(5-i)/5:.0f}',fill=MUTED,anchor='e',font=('Consolas',9))
            c.create_text(x0+(w-x0-20)*i/5,y0+16,text=f'{xmax*i/5:.0f}',fill=MUTED,font=('Consolas',9))
        c.create_text(18,10,text='g',fill=MUTED);c.create_text(w-8,y0+15,text='s',fill=MUTED)
        for key,ink in [('water_g',AMBER),('coffee_g',TEXT)]:
            points=[]
            for r in self.samples:
                if r[key] is not None:points.extend((x0+r['elapsed']/xmax*(w-x0-20),y0-r[key]/ymax*(y0-18)))
            if len(points)>=4:c.create_line(*points,fill=ink,width=2)

    def tick(self):
        self.clock.config(text=datetime.now().strftime('%Y.%m.%d  %H:%M:%S'))
        app=self.app
        if hasattr(app,'runner'):
            self.machine.config(text=app.live.cget('text') or '咖啡机未连接')
            if hasattr(self,'device_box'):self.device_box['values']=app.address['values']
            bridge=getattr(app,'terminal_bridge',None)
            self.usb.config(text=('●  '+bridge.port+' · 终端已连接') if bridge and bridge.connected else '○  终端未连接',fg=AMBER if bridge and bridge.connected else MUTED)
            if self.route=='咖啡':
                id=app.runner.brew_id if app.runner.busy else app.compact.brew
                rows=app.store.rows('SELECT * FROM brews WHERE id=?',(id,)) if id else app.store.rows('SELECT * FROM brews ORDER BY rowid DESC LIMIT 1')
                rec=app.compact.rec if app.compact.page=='preview' and not app.runner.busy else None
                signature=(rows[0]['id'] if rows else None,rows[0]['status'] if rows else None,app.compact.page,rec['id'] if rec else None)
                if signature!=self.signature:
                    self.signature=signature
                    b=rows[0] if rows else None
                    rec=app.compact.rec if app.compact.page=='preview' and not app.runner.busy else None
                    recipe=parse_recipe(rec['recipe_yaml'] if rec else b['recipe_yaml']) if rec or b else None
                    self.bean.config(text=app.store.one('beans',app.compact.bean)['name'] if rec else b['bean_name'] if b else '—')
                    self.number.config(text=app.store.brew_number(b['id']) if b and not rec else '')
                    self.brew_state.config(text='配方预览' if rec else STATUS[b['status']] if b else '')
                    for widget,value in zip(self.metrics,(recipe.dose_g,recipe.grind,recipe.total_water_ml,recipe.pours[0].temp_c) if recipe else ('—',)*4):widget.config(text=f'{value:g}' if isinstance(value,(int,float)) else value)
                self.samples=app.store.rows('SELECT * FROM telemetry WHERE brew_id=? ORDER BY elapsed,id',(rows[0]['id'],)) if rows and not rec else []
                self.draw_graph()
                latest=app.store.rows('SELECT * FROM brews ORDER BY rowid DESC LIMIT 3')
                if [r['id'] for r in latest]!=list(self.recent.get_children()) or any(self.recent.item(r['id'],'values')[-1]!=STATUS[r['status']] for r in latest):
                    self.recent.delete(*self.recent.get_children())
                    for r in latest:self.recent.insert('','end',iid=r['id'],text=app.store.brew_number(r['id']),values=(r['bean_name'],STATUS[r['status']]))
        self.job=self.root.after(1000,self.tick)

    def close(self):
        if self.job:self.root.after_cancel(self.job);self.job=None

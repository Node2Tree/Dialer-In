import copy
import math
import tkinter as tk
from tkinter import ttk

import yaml

from core import parse_recipe
from learning import DIMS, LABELS, PRIORS, PRIOR_VERSION, Learner, dot


def surface_recipe(baseline, grind, ratio, temperature, gentle):
    base = parse_recipe(baseline)
    raw = copy.deepcopy(yaml.safe_load(baseline))
    total = round(base.dose_g * ratio)
    volumes = [p.ml * total / base.total_water_ml for p in base.pours]
    amounts = [math.floor(v) for v in volumes]
    for i in sorted(range(len(volumes)), key=lambda i: (-(volumes[i] - amounts[i]), i))[:total - sum(amounts)]:
        amounts[i] += 1
    raw['grind'] = grind
    raw['ratio'] = total / base.dose_g
    delta = temperature - base.pours[0].temp_c
    for p, ml in zip(raw['pours'], amounts):
        p['ml'] = ml
        p['temp_c'] += delta
        if gentle:
            p['agitation'] = False
    if 'water_ml' in raw:
        raw['water_ml'] = total
    text = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
    parse_recipe(text)
    return text


class LearningSnapshot:
    def __init__(self, store, bean_id, user_id=None):
        pinned = store.rows('SELECT recipe_yaml FROM learning_baselines WHERE bean_id=?', (bean_id,))
        history = store.rows("SELECT recipe_yaml FROM brews WHERE bean_id=? AND status='completed' AND source!='模拟' ORDER BY rowid LIMIT 1", (bean_id,))
        recipes = store.rows('SELECT yaml AS recipe_yaml FROM recipes ORDER BY locked DESC,updated_at LIMIT 1')
        baseline = next((rows[0]['recipe_yaml'] for rows in (pinned, history, recipes) if rows), None)
        if baseline is None:
            raise ValueError('缺少基准配方')
        self.model = Learner(store, bean_id, baseline)
        self.store = store
        user_id=None if store.is_anonymous(user_id) else user_id
        self.user_id = user_id
        self.recommended = self.model.choose(user_id, '口味') if user_id else None
        self.observed = {}
        for brew in self.model.brews:
            key = self.model.key(brew['recipe_yaml'])
            self.observed.setdefault(key, []).append(brew)
        self.targets, self.weights, self.utility = self.model.preference(user_id) if user_id else ([0] * 4, [0] * 4, None)
        self.personal = [f for f in self.model.feedback if f['user_id'] == user_id]

    def cell(self, text):
        key = self.model.key(text)
        x = self.model.features(text)
        prediction = self.model.predict(text)
        return {
            'text': text, 'prediction': prediction,
            'delta': {d: prediction[d]['mean'] - min(4, max(0, dot(PRIORS[d], x))) for d in DIMS},
            'observed': self.observed.get(key, []), 'candidate': key in self.model.allowed,
            'recommended': bool(self.recommended and key == self.model.key(self.recommended)),
        }


import numpy as np
from matplotlib import rcParams, colormaps
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from tkinter import messagebox

rcParams['font.family'] = ['Microsoft YaHei', 'DejaVu Sans']
rcParams['axes.unicode_minus'] = False


def predict_field(model, grind, ratio, temperature, gentle, dim, layer):
    g, r, t = np.broadcast_arrays(grind, ratio, temperature)
    base = model.base
    agitation = -sum(p.agitation for p in base.pours) if gentle else 0
    x = np.stack([np.ones_like(g), (g-base.grind)/4,
                  (r-base.total_water_ml/base.dose_g)/2,
                  (t-base.pours[0].temp_c)/2, np.full_like(g, agitation)], axis=-1)
    mean, covariance = model.models[dim]
    prediction = np.clip(x @ np.asarray(mean), 0, 4)
    if layer == '不确定性 σ':
        return np.sqrt(np.maximum(0, np.einsum('...i,ij,...j->...', x, covariance, x)))
    if layer == '相对先验变化':
        return prediction - np.clip(x @ np.asarray(PRIORS[dim]), 0, 4)
    return prediction


class LearningView:
    def __init__(self, app, parent=None):
        self.app, self.store = app, app.store
        self.window = ttk.Frame(parent) if parent is not None else tk.Toplevel(app.root)
        if parent is not None:self.window.pack(fill='both',expand=True)
        else:
            self.window.title('学习');self.window.geometry('1040x760');self.window.minsize(900,640)
        self.beans = self.store.rows('SELECT * FROM beans ORDER BY is_default DESC,name')
        self.users = self.store.rows('SELECT * FROM users ORDER BY name')
        self.snapshot = None
        self.draw_key = None
        self.rotation = (22, -55)
        self.artists = {}
        bar = ttk.Frame(self.window, padding=6)
        bar.pack(fill='x')
        self.bean = app.combo(bar, '豆子', [b['name'] for b in self.beans], 22)
        self.user = app.combo(bar, '用户', ['—']+[u['name'] for u in self.users], 14)
        ttk.Button(bar, text='刷新', command=lambda: app.guard(self.refresh)).pack(side='left')
        ttk.Button(bar, text='详情', command=self.details).pack(side='right')
        controls = ttk.Frame(self.window)
        controls.pack(fill='x')
        self.mode = app.combo(controls, '视图', ('三维','切片'), 6)
        self.agitation = app.combo(controls, '搅拌', ('原配置','关闭'), 8)
        self.layer = app.combo(controls, '图层', ('预测强度','不确定性 σ','相对先验变化'), 15)
        self.temp = tk.DoubleVar(value=91)
        self.temp_label = ttk.Label(controls, width=7)
        self.temp_label.pack(side='left', padx=(8,0))
        self.slider = ttk.Scale(controls, from_=87, to=95, variable=self.temp, command=self.schedule)
        self.slider.pack(side='left', fill='x', expand=True, padx=6)
        self.figure = Figure(figsize=(10,6.3), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self.window)
        self.canvas.get_tk_widget().pack(fill='both', expand=True)
        footer = ttk.Frame(self.window, padding=6)
        footer.pack(fill='x')
        ttk.Label(footer,text='● 实测  ★ 推荐').pack(side='left')
        self.detail = tk.StringVar(value='')
        ttk.Label(footer,textvariable=self.detail).pack(side='right')
        self.canvas.mpl_connect('pick_event',self.pick)
        self.canvas.mpl_connect('button_release_event',self.rotated)
        self.job = None
        if parent is None:self.window.protocol('WM_DELETE_WINDOW',self.close)
        for box in (self.mode,self.agitation,self.layer):
            box.bind('<<ComboboxSelected>>',lambda e: app.guard(self.draw))
        for box in (self.bean,self.user):
            box.bind('<<ComboboxSelected>>',lambda e: app.guard(self.reload))
        selected = app.compact.user
        self.user.current(next((i+1 for i,u in enumerate(self.users) if u['id']==selected),0))
        chosen = getattr(app.compact,'bean',None)
        if self.beans:
            self.bean.current(next((i for i,b in enumerate(self.beans) if b['id']==chosen),0))
            self.reload()

    def refresh(self):
        bid=self.beans[self.bean.current()]['id'] if self.beans and self.bean.current()>=0 else None
        uid=self.users[self.user.current()-1]['id'] if self.user.current()>0 else None
        self.beans=self.store.rows('SELECT * FROM beans ORDER BY is_default DESC,name')
        self.users=self.store.rows('SELECT * FROM users ORDER BY name')
        self.bean['values']=[b['name'] for b in self.beans]
        self.user['values']=['—']+[u['name'] for u in self.users]
        self.user.current(next((i+1 for i,u in enumerate(self.users) if u['id']==uid),0))
        if self.beans:
            self.bean.current(next((i for i,b in enumerate(self.beans) if b['id']==bid),0))
            self.reload()

    def reload(self):
        bid=self.app.combo_id(self.bean,self.beans)
        uid=self.users[self.user.current()-1]['id'] if self.user.current()>0 else None
        self.snapshot=LearningSnapshot(self.store,bid,uid)
        recipes=[parse_recipe(t) for t in self.snapshot.model.texts]
        self.grange=(min(r.grind for r in recipes),max(r.grind for r in recipes))
        self.rrange=(min(r.total_water_ml/r.dose_g for r in recipes),max(r.total_water_ml/r.dose_g for r in recipes))
        self.trange=(min(r.pours[0].temp_c for r in recipes),max(r.pours[0].temp_c for r in recipes))
        self.slider.config(from_=self.trange[0],to=self.trange[1])
        self.temp.set(self.snapshot.model.base.pours[0].temp_c)
        self.draw()

    def schedule(self, value=None):
        self.temp_label.config(text=f'{self.temp.get():.1f}℃')
        if self.job:
            self.window.after_cancel(self.job)
        self.job=self.window.after(120,self.draw)

    def draw(self):
        if self.job:
            self.window.after_cancel(self.job)
        self.job=None
        if not self.snapshot:
            return
        self.temp_label.config(text=f'{self.temp.get():.1f}℃')
        draw_key=(self.snapshot,self.mode.get(),self.agitation.get(),self.layer.get(),self.temp.get())
        if draw_key==self.draw_key:
            return
        self.figure.clear()
        self.artists={}
        self.axes={}
        three=self.mode.get()=='三维'
        model=self.snapshot.model
        gentle=self.agitation.get()=='关闭'
        g=np.linspace(*self.grange,41 if not three else 25)
        r=np.linspace(*self.rrange,81 if not three else 25)
        G,R=np.meshgrid(g,r)
        temperatures=sorted(set([self.trange[0],self.temp.get(),self.trange[1]])) if three else [self.temp.get()]
        fields={(d,t):predict_field(model,G,R,t,gentle,d,self.layer.get()) for d in DIMS for t in temperatures}
        maximum=4 if self.layer.get()=='预测强度' else max(.01,max(float(np.max(np.abs(v))) for v in fields.values()))
        norm=Normalize(-maximum if self.layer.get()=='相对先验变化' else 0, maximum)
        cmap=colormaps['coolwarm' if self.layer.get()=='相对先验变化' else 'viridis']
        for i,(dim,label) in enumerate(zip(DIMS,LABELS)):
            ax=self.figure.add_subplot(2,2,i+1,projection='3d' if three else None)
            self.axes[dim]=ax
            ax.set_title(label,loc='left',fontsize=11,pad=2)
            if three:
                for axis in (ax.xaxis,ax.yaxis,ax.zaxis):
                    axis.set_pane_color((.04,.06,.05,1));axis._axinfo['grid']['color']='#34413c'
            if three:
                levels=np.linspace(norm.vmin,norm.vmax,65)
                for t in temperatures:
                    alpha=.72 if abs(t-self.temp.get())<.01 else .24
                    if self.grange[0]<self.grange[1] and self.rrange[0]<self.rrange[1]:
                        ax.contourf(G,R,fields[(dim,t)],zdir='z',offset=t,levels=levels,cmap=cmap,norm=norm,alpha=alpha,antialiased=False)
                    else:
                        ax.plot_surface(G,R,np.full_like(G,t),facecolors=cmap(norm(fields[(dim,t)])),shade=False,linewidth=0,antialiased=False,alpha=alpha)
                ax.set_xlim(*self.grange)
                ax.set_ylim(*self.rrange)
                ax.view_init(*self.rotation)
                ax.set_zlabel('℃',labelpad=0)
                ax.set_zlim(self.trange[0]-.2,self.trange[1]+.2)
                ax.set_box_aspect((1.3,1, .8))
            else:
                ax.imshow(fields[(dim,temperatures[0])],origin='lower',extent=(*self.grange,*self.rrange),aspect='auto',interpolation='bicubic',cmap=cmap,norm=norm)
            ax.set_xlabel('研磨',labelpad=0)
            ax.set_ylabel('粉水比 1:',labelpad=0)
            ax.tick_params(labelsize=8,pad=0)
            for key,brews in self.snapshot.observed.items():
                valid=[b for b in brews if any(f['brew_id']==b['id'] and f[dim] is not None for f in model.feedback)]
                if valid:
                    self.point(ax,valid[0]['recipe_yaml'],'o',dim,valid,three,gentle)
            if self.snapshot.recommended:
                self.point(ax,self.snapshot.recommended,'*',dim,[],three,gentle)
        self.figure.subplots_adjust(left=.05,right=.88,bottom=.07,top=.95,hspace=.23,wspace=.12)
        cbax=self.figure.add_axes([.92,.16,.018,.68])
        self.figure.colorbar(ScalarMappable(norm=norm,cmap=cmap),cax=cbax)
        self.draw_key=draw_key
        self.canvas.draw_idle()

    def point(self,ax,text,marker,dim,brews,three,gentle):
        r=parse_recipe(text)
        expected=[False]*len(r.pours) if gentle else [p.agitation for p in self.snapshot.model.base.pours]
        if [p.agitation for p in r.pours]!=expected or (not three and abs(r.pours[0].temp_c-self.temp.get())>.51):
            return
        coords=([r.grind],[r.total_water_ml/r.dose_g])
        if three:
            coords+=([r.pours[0].temp_c],)
        artist=ax.scatter(*coords,marker=marker,s=90 if marker=='*' else 32,c='#f97316' if marker=='*' else '#e8eceb',edgecolors='white',linewidths=.5,picker=7,**({'depthshade':False} if three else {}))
        self.artists[artist]=(text,dim,brews,marker)

    def pick(self,event):
        if event.artist not in self.artists:
            return
        text,dim,brews,marker=self.artists[event.artist]
        r=parse_recipe(text)
        p=self.snapshot.model.predict(text)[dim]
        label=LABELS[DIMS.index(dim)]
        prefix='推荐' if marker=='*' else '实测 '+','.join(self.store.brew_number(b['id']) for b in brews)
        if brews:
            values=[]
            n=0
            for b in brews:
                people={}
                for f in self.snapshot.model.feedback:
                    if f['brew_id']==b['id'] and f[dim] is not None:
                        people.setdefault(f.get('rater_key') or f['user_id'],[]).append(f[dim])
                means=[sum(v)/len(v) for v in people.values()]
                if means:
                    values.append(sum(means)/len(means))
                    n+=sum(len(v) for v in people.values())
            if values:
                prefix+=f' · {label}实测 {sum(values)/len(values):.2f}（{n}评）'
        self.detail.set(f'{prefix} · {r.grind} / 1:{r.total_water_ml/r.dose_g:g} / {r.pours[0].temp_c}℃ · {label}预测 {p["mean"]:.2f} σ{p["sd"]:.2f}')

    def rotated(self,event):
        if self.mode.get()!='三维' or event.inaxes not in self.axes.values():
            return
        self.rotation=(event.inaxes.elev,event.inaxes.azim)
        for ax in self.axes.values():
            ax.view_init(*self.rotation)
        self.canvas.draw_idle()

    def details(self):
        if not self.snapshot:
            return
        m=self.snapshot.model
        counts='\n'.join(f'{label}：{m.counts[d]["brews"]}次冲煮 / {m.counts[d]["ratings"]}份评价' for label,d in zip(LABELS,DIMS))
        model = self.snapshot.model
        directions = model.adjustment_summary(model.personal_feedback(self.snapshot.user_id)[0])
        target = ' · '.join(f'{label} {direction or "—"}' for label, direction in zip(LABELS, directions))
        messagebox.showinfo('学习',f'{counts}\n个人调整方向：{target}\n{PRIOR_VERSION}\n连续颜色为模型预测，不增加实测样本。',parent=self.window)

    def close(self):
        if self.job:
            self.window.after_cancel(self.job)
        self.window.unbind('<MouseWheel>')
        self.window.unbind('<Destroy>')
        if self.canvas._idle_draw_id:
            self.canvas.get_tk_widget().after_cancel(self.canvas._idle_draw_id)
            self.canvas._idle_draw_id = None
        self.window.destroy()

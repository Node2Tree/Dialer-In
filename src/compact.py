import tkinter as tk
import uuid
from datetime import datetime, timedelta, timezone
from tkinter import messagebox, simpledialog, ttk

from core import score_value, STATUS, parse_recipe
from learning import DIMS, LABELS, TASTES, recommend


class Compact:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.frame = ttk.Frame(app.desktop.flow_host, padding=(0,0,0,0))
        self.user = None
        self.mode = '鉴定'
        self.brew = None
        self.rec = None
        self.page = ''
        self.source = tk.StringVar(value='BLE')
        self.address = tk.StringVar(value=app.address.get())
        self.device_values = []
        self.taste = tk.StringVar(value='默认')
        top = ttk.Frame(self.frame)
        top.pack(fill='x')
        self.title = ttk.Label(top,style="Title.TLabel")
        self.title.pack(side='left')
        self.body = ttk.Frame(self.frame)
        self.body.pack(fill='both', expand=True, pady=(12, 0))
        self.users()

    def action(self, parent, text, fn):
        button = ttk.Button(parent, text=text, style='Primary.TButton' if text in ('下一步','冲煮','保存反馈') else 'TButton', command=lambda: self.app.guard(fn))
        button.pack(fill='x', pady=5)
        return button

    def clear(self, page, title):
        self.page = page
        self.title.config(text=title)
        for child in self.body.winfo_children():
            child.destroy()

    def field(self, label, values, variable=None):
        row = ttk.Frame(self.body)
        row.pack(fill='x', pady=5)
        ttk.Label(row, text=label, width=7).pack(side='left')
        box = ttk.Combobox(row, values=values, textvariable=variable, state='readonly')
        box.pack(side='left', fill='x', expand=True)
        if values and variable is None:
            box.current(0)
        return box

    def users(self):
        self.clear('users', '用户')
        self.user_rows = self.store.rows('SELECT * FROM users ORDER BY name')
        self.user_list = ttk.Treeview(self.body, columns=('name',), show='tree', selectmode='browse', height=8)
        self.user_list.column('#0', width=380)
        self.user_list.pack(fill='both', expand=True)
        for user in self.user_rows:
            self.user_list.insert('', 'end', iid=user['id'], text=user['name'])
        self.user_list.bind('<ButtonRelease-1>', lambda e: self.app.guard(self.select_user) if self.user_list.selection() else None)
        self.user_list.bind('<Return>', lambda e: self.app.guard(self.select_user))
        self.action(self.body, '下一步', self.select_user)

    def select_user(self):
        chosen = self.user_list.selection()
        if not chosen:
            raise ValueError('请选择用户')
        self.user = chosen[0]
        self.taste.set('默认')
        self.modes()

    def modes(self):
        self.clear('modes', self.store.one('users', self.user)['name'])
        self.action(self.body, '鉴赏模式', lambda: self.select_mode('鉴定'))
        self.action(self.body, '享用模式', lambda: self.select_mode('口味'))
        self.action(self.body, '历史 / 反馈', self.history)
        self.action(self.body, '按编号评价', self.join_brew)
        self.action(self.body, '切换用户', self.users)

    def select_mode(self, mode):
        self.mode = mode
        self.taste.set('默认')
        self.config()

    def config(self):
        self.clear('config', '鉴赏模式' if self.mode == '鉴定' else '享用模式')
        self.bean_rows = self.store.rows('SELECT * FROM beans ORDER BY is_default DESC,name')
        self.recipe_rows = self.store.rows('SELECT * FROM recipes ORDER BY locked DESC,updated_at DESC')
        self.bean_box = self.field('豆子', [b['name'] for b in self.bean_rows])
        self.recipe_box = self.field('基准', [r['name'] for r in self.recipe_rows])
        if self.mode == '口味':
            self.taste_box = self.field('口味', tuple(TASTES), self.taste)
        self.source_box = self.field('来源', ('BLE', '手动', '模拟'), self.source)
        row = ttk.Frame(self.body)
        row.pack(fill='x', pady=5)
        ttk.Label(row, text='咖啡机', width=7).pack(side='left')
        self.device_box = ttk.Combobox(row, textvariable=self.address, values=self.device_values)
        self.device_box.pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='扫描', command=lambda: self.app.guard(self.scan)).pack(side='right')
        self.action(self.body, '下一步', self.preview)
        self.action(self.body, '返回', self.modes)

    def scan(self):
        self.app.scan()
        self.title.config(text='扫描中')

    def devices(self, values):
        self.device_values = values
        if self.page == 'config':
            self.device_box['values'] = values
            if values:
                self.address.set(values[0])
            self.title.config(text='鉴赏模式' if self.mode == '鉴定' else '享用模式')

    def preview(self):
        if self.app.runner.busy:
            raise ValueError('已有任务')
        self.bean = self.app.combo_id(self.bean_box, self.bean_rows)
        self.recipe = self.app.combo_id(self.recipe_box, self.recipe_rows)
        self.rec = recommend(self.store, self.recipe, self.user, self.bean, self.mode, self.taste.get() if self.mode == '口味' else '默认')
        self.session = (self.recipe, self.user, self.bean, self.mode, self.source.get(), self.address.get().strip().split(' ', 1)[0])
        self.clear('preview', '鉴赏模式' if self.mode == '鉴定' else f"享用模式 · {self.rec['taste']}")
        r = parse_recipe(self.rec['recipe_yaml'])
        for text in (self.store.one('beans', self.bean)['name'], f'{r.dose_g}g · 研磨 {r.grind} · 水 {r.total_water_ml}ml', f"{r.pours[0].temp_c}℃ · 1:{r.total_water_ml / r.dose_g:g} · 搅拌{'开' if any(p.agitation for p in r.pours) else '关'}", self.session[4]):
            ttk.Label(self.body, text=text, wraplength=420).pack(anchor='w', pady=5)
        if self.mode == '口味':
            if self.rec['taste'] != '默认' and self.rec['taste_applied']:
                ttk.Label(self.body, text='先验辅助，待品鉴').pack(anchor='w', pady=5)
            if self.rec['taste'] != '默认' and not self.rec['taste_applied']:
                ttk.Label(self.body, text='数据或范围受限，沿用默认').pack(anchor='w', pady=5)
        self.action(self.body, '冲煮', self.start)
        self.action(self.body, '返回', self.config)

    def start(self):
        if self.page != 'preview' or self.rec is None:
            raise ValueError('请重新生成推荐')
        if self.app.runner.busy:
            raise ValueError('已有任务')
        r, u, b, mode, source, address = self.session
        if source == 'BLE':
            if not address:
                raise ValueError('请选择咖啡机')
            if not messagebox.askyesno('下发配方', '下发推荐配方？冲煮需在机器上确认。', parent=self.app.root):
                return
        self.brew = self.store.create_brew(r, u, b, mode, source, self.rec['id'])
        self.rec = None
        if source != '手动':
            self.app.runner.begin(self.brew, source, address, self.store.one('brews', self.brew)['recipe_yaml'])
        self.app.refresh_brews(self.brew)
        self.monitor()

    def monitor(self):
        brew = self.store.one('brews', self.brew)
        self.clear('brewing', self.store.brew_number(self.brew))
        self.state = ttk.Label(self.body, text=STATUS[brew['status']], wraplength=420)
        self.state.pack(pady=20)
        if brew['source'] == '手动' and brew['status'] == 'manual':
            self.action(self.body, '完成', lambda: self.manual('completed'))
            self.action(self.body, '取消', lambda: self.manual('cancelled'))
            self.action(self.body, '失败', lambda: self.manual('error'))
        elif self.app.runner.busy and self.app.runner.brew_id == self.brew:
            self.action(self.body, '取消任务', self.app.cancel_brew)
        self.action(self.body, '曲线', lambda: self.app.open_curve(self.brew))
        self.action(self.body, '稍后 / 历史', self.history)
        self.tick()

    def manual(self, status):
        self.store.status(self.brew, status, '人工记录')
        self.app.refresh_brews(self.brew)
        self.monitor()

    def tick(self):
        if self.page != 'brewing' or not self.brew:
            return
        rows = self.store.rows('SELECT * FROM brews WHERE id=?', (self.brew,))
        if not rows:
            self.history()
            return
        brew = rows[0]
        self.state.config(text=STATUS[brew['status']])
        if brew['status'] == 'completed':
            self.feedback()

    def feedback(self, evaluator_id=None, observation_id=None):
        brew = self.store.one('brews', self.brew)
        if brew['status'] != 'completed':
            self.monitor()
            return
        self.clear('feedback', f'{self.store.brew_number(self.brew)} · 反馈')
        self.evaluators = self.store.rows('SELECT * FROM users ORDER BY name')
        self.evaluator_box = self.field('评价者', [u['name'] for u in self.evaluators])
        self.evaluator_box.current(next(i for i, u in enumerate(self.evaluators) if u['id'] == (evaluator_id or self.user)))
        self.observation_box = self.field('评价', ())
        self.evaluator_box.bind('<<ComboboxSelected>>', lambda e: self.app.guard(lambda:self.feedback(self.app.combo_id(self.evaluator_box,self.evaluators))))
        self.observation_box.bind('<<ComboboxSelected>>', lambda e: self.app.guard(lambda: self.load_observation(True)))
        sensory_only=self.store.anonymous_feedback(self.brew,self.app.combo_id(self.evaluator_box,self.evaluators))
        self.scores, self.directions = [], {}
        for label, dim in zip(LABELS, DIMS):
            row = ttk.Frame(self.body)
            row.pack(fill='x', pady=5)
            ttk.Label(row, text=label, width=5).pack(side='left')
            score = ttk.Combobox(row, values=('', 0, 1, 2, 3, 4), state='readonly', width=6)
            score.pack(side='left', padx=5)
            score.set('')
            self.scores.append(score)
            if not sensory_only:
                direction = ttk.Combobox(row, values=('', '减少', '不变', '增加'), state='readonly', width=8)
                direction.pack(side='left', padx=5)
                self.directions[label] = direction
        self.scores.append(ttk.Combobox(self.body) if sensory_only else self.field('满意', ('', 1, 2, 3, 4, 5)))
        self.saved = ttk.Label(self.body)
        self.saved.pack(anchor='w')
        self.action(self.body, '保存反馈', self.save_feedback)
        self.action(self.body, '返回', self.modes)
        self.load_observation(observation_id=observation_id)

    def load_observation(self, preserve=False, observation_id=None):
        user = self.app.combo_id(self.evaluator_box, self.evaluators)
        if not preserve:
            self.observations = self.store.observations(self.brew, user)
            self.observation_box['values'] = ['新评价'] + [f"{len(self.observations)-i} · {datetime.fromisoformat(f['observed_at']).astimezone(timezone(timedelta(hours=8))).strftime('%m-%d %H:%M:%S')}" for i, f in enumerate(self.observations)]
            index = next((i + 1 for i, f in enumerate(self.observations) if f['observation_id'] == observation_id), 1 if self.observations else 0)
            self.observation_box.current(index)
        index = self.observation_box.current() - 1
        f = self.observations[index] if index >= 0 else None
        self.observation_id = f['observation_id'] if f else uuid.uuid4().hex
        self.feedback_session = (self.brew, user, self.store.one('brews', self.brew)['mode'])
        for box in (*self.scores, *self.directions.values()):
            box.set('')
        self.saved.config(text='')
        if f:
            import json
            for box, dim in zip(self.scores, (*DIMS, 'liking')):
                box.set('' if f[dim] is None else f[dim])
            for label, value in json.loads(f['adjustments']).items():
                if label in self.directions:
                    self.directions[label].set(value)

    def join_brew(self):
        number = simpledialog.askstring('评价', '冲煮编号', parent=self.app.root)
        if number is None:
            return
        id = self.store.resolve_brew(number.strip())
        if self.store.one('brews', id)['status'] != 'completed':
            raise ValueError('仅完成冲煮可评价')
        self.brew = id
        self.feedback()

    def save_feedback(self):
        id, user, mode = self.feedback_session
        if self.page != 'feedback' or (id, user) != (self.brew, self.app.combo_id(self.evaluator_box, self.evaluators)):
            raise ValueError('反馈会话已变化')
        scores = [score_value(c.get()) for c in self.scores]
        directions = {k: c.get() for k, c in self.directions.items() if c.get()}
        if not any(v is not None for v in scores) and not directions:
            raise ValueError('请填写反馈')
        self.store.add_feedback(id, user, mode, scores, directions, self.observation_id)
        self.app.refresh_brews(id)
        self.feedback(user, self.observation_id)
        self.saved.config(text='已保存')

    def history(self):
        self.clear('history', '历史 / 反馈')
        self.records = ttk.Treeview(self.body, columns=('number', 'bean', 'status'), show='headings', selectmode='browse', height=8)
        for name, text, width in (('number', '编号', 140), ('bean', '豆子', 160), ('status', '状态', 90)):
            self.records.heading(name, text=text)
            self.records.column(name, width=width, minwidth=40)
        self.records.pack(fill='both', expand=True)
        for b in self.store.rows('SELECT * FROM brews WHERE user_id=? OR id IN (SELECT brew_id FROM feedback WHERE user_id=?) ORDER BY rowid DESC', (self.user, self.user)):
            self.records.insert('', 'end', iid=b['id'], values=(self.store.brew_number(b['id']), b['bean_name'], STATUS[b['status']]))
        self.action(self.body, '打开 / 反馈', self.open_record)
        self.action(self.body, '曲线', lambda: self.app.open_curve(self.selected()))
        self.action(self.body, '删除', self.delete)
        self.action(self.body, '返回', self.modes)

    def selected(self):
        rows = self.records.selection()
        if not rows:
            raise ValueError('请选择冲煮记录')
        return rows[0]

    def open_record(self):
        self.brew = self.selected()
        self.monitor()

    def delete(self):
        id = self.selected()
        if self.store.one('brews', id)['user_id'] != self.user:
            raise ValueError('仅创建者可删除；其他记录请在管理中处理')
        if self.app.runner.busy and self.app.runner.brew_id == id:
            raise ValueError('请先结束冲煮任务')
        if messagebox.askyesno('删除', f'删除 {self.store.brew_number(id)} 及其反馈？', parent=self.app.root):
            self.store.delete_brew(id)
            self.rec = None
            self.app.recommendation = None
            self.app.prediction.config(text='')
            self.app.feedback_brew = None
            self.app.feedback_context = None
            self.app.detail.config(state='normal')
            self.app.detail.delete('1.0', 'end')
            self.app.detail.config(state='disabled')
            self.app.feedback_tree.delete(*self.app.feedback_tree.get_children())
            self.app.refresh_brews()
            self.history()

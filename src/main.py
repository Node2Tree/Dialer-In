import argparse
import json
import queue
import uuid
import tkinter as tk
from datetime import datetime, timedelta, timezone
from tkinter import filedialog, messagebox, simpledialog, ttk

from xbloom_ble.config import load
from core import score_value, ROOT, MODES, SOURCES, STATUS, Store, parse_recipe
from machine import Runner
from learning import recommend, LABELS, DIMS
from ui_labels import ModeCombobox, mode_name


def display_time(value):
    return datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=8))).strftime('%m-%d %H:%M:%S')


class App:
    def __init__(self, root, db_path, terminal_port=None):
        self.root = root
        self.store = Store(db_path)
        self.store.recover()
        errors = self.store.import_baselines(ROOT / 'recipes')
        self.q = queue.Queue()
        self.runner = Runner(self.q)
        self.recipe_id = None
        self.dirty = False
        self.loading_editor = False
        self.devices = {}
        self.recommendation = None
        self.feedback_brew = None
        self.feedback_context = None
        root.title('Dialer-In')
        from desktop import Desktop
        self.desktop = Desktop(self)
        self.management = ttk.Frame(self.desktop.workspace)
        bar = self.desktop.connections
        ttk.Label(bar,text='终端',style='Title.TLabel').pack(anchor='w',pady=(0,24))
        bar = ttk.Frame(self.desktop.connections)
        bar.pack(fill='x')
        self.terminal_port = ttk.Combobox(bar, width=12)
        self.terminal_port.pack(side='left',padx=6)
        self.terminal_port.set(terminal_port or '')
        ttk.Button(bar,text='连接终端',command=lambda:self.guard(self.connect_terminal)).pack(side='left')
        self.terminal_status = ttk.Label(bar)
        self.terminal_status.pack(side='left',padx=6)
        self.terminal_bridge = None
        self.tabs = ttk.Notebook(self.management,style="Workspace.TNotebook")
        self.tabs.pack(fill='both', expand=True, padx=6, pady=6)
        self.recipe_tab = ttk.Frame(self.tabs, padding=6)
        self.brew_tab = ttk.Frame(self.tabs, padding=6)
        self.people_tab = ttk.Frame(self.tabs, padding=6)
        for frame, label in ((self.recipe_tab, '配方'), (self.brew_tab, '冲煮 / 反馈'), (self.people_tab, '用户 / 豆')):
            self.tabs.add(frame, text=label)
        self.build_recipes()
        self.build_brews()
        self.build_people()
        self.refresh_entities()
        self.refresh_recipes()
        self.refresh_brews()
        from compact import Compact
        self.compact = Compact(self)
        self.desktop.build_devices()
        self.show_compact()
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.poll_job = root.after(100, self.poll)
        if terminal_port:
            self.connect_terminal()
        if errors:
            messagebox.showerror('配方导入', '\n'.join(errors), parent=root)

    def button(self, parent, text, command):
        widget = ttk.Button(parent, text=text, command=lambda: self.guard(command))
        widget.pack(side='left', padx=2, pady=2)
        return widget

    def guard(self, fn):
        try:
            return fn()
        except Exception as exc:
            messagebox.showerror('错误', str(exc), parent=self.root)

    def combo(self, parent, label, values=(), width=16):
        ttk.Label(parent, text=label).pack(side='left', padx=(5, 3))
        c = (ModeCombobox if values == MODES else ttk.Combobox)(parent, values=values, state='readonly', width=width)
        c.pack(side='left', padx=2, pady=3)
        if values:
            c.current(0)
        return c

    def tree(self, parent, columns, widths, height=8):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        t = ttk.Treeview(frame, columns=columns, show='headings', selectmode='browse', height=height)
        for col, width in zip(columns, widths):
            t.heading(col, text=col)
            t.column(col, width=width, minwidth=45)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=t.yview)
        t.configure(yscrollcommand=scroll.set)
        t.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        return t

    def textbox(self, parent, height=10):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        box = tk.Text(frame, height=height, wrap='none', undo=True, font=('Consolas', 11), bg='#101615',fg='#e8eceb',insertbackground='#ff8c32',selectbackground='#533721',relief='flat',padx=14,pady=12)
        sy = ttk.Scrollbar(frame, command=box.yview)
        sx = ttk.Scrollbar(frame, orient='horizontal', command=box.xview)
        box.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sx.pack(side='bottom', fill='x')
        sy.pack(side='right', fill='y')
        box.pack(side='left', fill='both', expand=True)
        return box

    def build_recipes(self):
        split = ttk.Panedwindow(self.recipe_tab, orient='horizontal')
        split.pack(fill='both', expand=True)
        left, right = ttk.Frame(split), ttk.Frame(split)
        split.add(left, weight=1)
        split.add(right, weight=3)
        self.recipes = self.tree(left, ('名称', '只读'), (140, 48), 15)
        self.recipes.bind('<<TreeviewSelect>>', lambda e: self.guard(self.select_recipe))
        bar = ttk.Frame(right)
        bar.pack(fill='x')
        for text, cmd in (('新建', self.new_recipe), ('复制', self.copy_recipe), ('导入', self.import_recipe), ('验证', self.validate_recipe), ('保存', self.save_recipe)):
            self.button(bar, text, cmd)
        self.editor_status = ttk.Label(bar)
        self.editor_status.pack(side='left', padx=6)
        self.editor = self.textbox(right, 25)
        self.editor.bind('<<Modified>>', self.modified)

    def modified(self, event=None):
        if self.editor.edit_modified():
            if not self.loading_editor:
                self.dirty = True
                self.editor_status.config(text='未保存')
            self.editor.edit_modified(False)

    def discard(self):
        return not self.dirty or messagebox.askyesno('未保存', '放弃未保存修改？', parent=self.root)

    def set_editor(self, text, locked=False):
        self.loading_editor = True
        self.editor.config(state='normal')
        self.editor.delete('1.0', 'end')
        self.editor.insert('1.0', text)
        self.editor.edit_modified(False)
        self.editor.config(state='disabled' if locked else 'normal')
        self.loading_editor = False
        self.dirty = False
        self.editor_status.config(text='基准只读' if locked else '')

    def refresh_recipes(self, chosen=None):
        self.recipe_rows = self.store.rows('SELECT * FROM recipes ORDER BY locked DESC,updated_at DESC')
        self.recipes.delete(*self.recipes.get_children())
        for row in self.recipe_rows:
            self.recipes.insert('', 'end', iid=row['id'], values=(row['name'], '✓' if row['locked'] else ''))
        self.brew_recipe['values'] = [r['name'] for r in self.recipe_rows]
        if self.recipe_rows:
            self.brew_recipe.current(next((i for i, r in enumerate(self.recipe_rows) if r['id'] == chosen), 0))
            if chosen:
                self.recipes.selection_set(chosen)

    def select_recipe(self):
        selection = self.recipes.selection()
        if not selection or selection[0] == self.recipe_id:
            return
        if not self.discard():
            if self.recipe_id:
                self.recipes.selection_set(self.recipe_id)
            return
        row = self.store.one('recipes', selection[0])
        self.recipe_id = row['id']
        self.set_editor(row['yaml'], row['locked'])

    def new_recipe(self):
        if not self.discard():
            return
        self.recipe_id = None
        self.recipes.selection_remove(*self.recipes.selection())
        self.set_editor('name: 新配方\ndose_g: 10\ngrind: 55\nratio: 15\npours:\n  - {ml: 30, temp_c: 91, pattern: spiral, agitation: true, pause_s: 30, rpm: 100, flow_ml_s: 3.0}\n  - {ml: 120, temp_c: 91, pattern: spiral, pause_s: 0, rpm: 100, flow_ml_s: 3.0}\n')
        self.dirty = True
        self.editor_status.config(text='未保存')

    def copy_recipe(self):
        recipe = parse_recipe(self.editor.get('1.0', 'end-1c'))
        recipe.name += ' 副本'
        import yaml
        self.recipe_id = None
        self.recipes.selection_remove(*self.recipes.selection())
        self.set_editor(yaml.safe_dump(recipe.to_dict(), allow_unicode=True, sort_keys=False))
        self.dirty = True
        self.editor_status.config(text='未保存')

    def import_recipe(self):
        if not self.discard():
            return
        path = filedialog.askopenfilename(filetypes=[('YAML', '*.yaml *.yml')], parent=self.root)
        if path:
            from pathlib import Path
            text = Path(path).read_text(encoding='utf-8-sig')
            parse_recipe(text)
            self.recipe_id = None
            self.recipes.selection_remove(*self.recipes.selection())
            self.set_editor(text)
            self.dirty = True
            self.editor_status.config(text='未保存')

    def validate_recipe(self):
        r = parse_recipe(self.editor.get('1.0', 'end-1c'))
        self.editor_status.config(text=f'有效 · {r.total_water_ml} ml' + (' · 未保存' if self.dirty else ''))

    def save_recipe(self):
        self.recipe_id = self.store.save_recipe(self.editor.get('1.0', 'end-1c'), self.recipe_id)
        self.dirty = False
        self.editor_status.config(text='已保存')
        self.refresh_recipes(self.recipe_id)

    def build_people(self):
        self.entity_trees = {}
        for table, label in (('users', '用户'), ('beans', '豆')):
            frame = ttk.Frame(self.people_tab)
            frame.pack(side='left', fill='both', expand=True, padx=4)
            bar = ttk.Frame(frame)
            bar.pack(fill='x')
            ttk.Label(bar, text=label).pack(side='left', padx=4)
            self.button(bar, '新增', lambda t=table: self.edit_entity(t))
            self.button(bar, '改名', lambda t=table: self.edit_entity(t, True))
            if table == 'beans':
                self.button(bar, '设为默认', self.set_default)
            else:
                self.button(bar,'并入匿名',self.anonymize_user)
            self.entity_trees[table] = self.tree(frame, ('名称', '默认') if table == 'beans' else ('名称',), (180, 50))

    def edit_entity(self, table, edit=False):
        selection = self.entity_trees[table].selection()
        if edit and not selection:
            raise ValueError('请选择记录')
        id = selection[0] if edit else None
        name = simpledialog.askstring('豆' if table == 'beans' else '用户', '名称', initialvalue=self.store.one(table, id)['name'] if id else '', parent=self.root)
        if name is not None:
            self.store.entity(table, name, id)
            self.refresh_entities()

    def anonymize_user(self):
        selection=self.entity_trees['users'].selection()
        if not selection:raise ValueError('请选择用户')
        user=self.store.one('users',selection[0])
        if self.store.is_anonymous(user['id']):raise ValueError('已是匿名用户')
        if self.runner.busy:raise ValueError('请先结束冲煮任务')
        count=self.store.rows('SELECT COUNT(*) AS n FROM brews WHERE user_id=?',(user['id'],))[0]['n']
        if not messagebox.askyesno('并入匿名',f"{user['name']} · {count}次冲煮\n保留感官评价，移除相关个人偏好并删除该用户？",parent=self.root):return
        self.store.anonymize_user(user['id'])
        self.recommendation=None;self.prediction.config(text='')
        self.feedback_brew=None;self.feedback_context=None
        self.refresh_entities();self.refresh_brews()
        self.compact.rec=None
        if self.compact.user==user['id']:
            from core import ANONYMOUS
            self.compact.user=ANONYMOUS
        self.compact.users()
        if hasattr(self,'learning_view') and self.learning_view.window.winfo_exists():self.learning_view.refresh()

    def set_default(self):
        selection = self.entity_trees['beans'].selection()
        if not selection:
            raise ValueError('请选择豆')
        self.store.default_bean(selection[0])
        self.refresh_entities()

    def fill_combo(self, combo, rows, preferred=None):
        old = combo.get()
        combo['values'] = [r['name'] for r in rows]
        if rows:
            names = list(combo['values'])
            combo.current(next((i for i, r in enumerate(rows) if r['id'] == preferred), names.index(old) if old in names else 0))
        else:
            combo.set('')

    def refresh_entities(self):
        self.users = self.store.rows('SELECT * FROM users ORDER BY name')
        self.beans = self.store.rows('SELECT * FROM beans ORDER BY is_default DESC,name')
        for table, rows in (('users', self.users), ('beans', self.beans)):
            tree = self.entity_trees[table]
            tree.delete(*tree.get_children())
            for r in rows:
                tree.insert('', 'end', iid=r['id'], values=(r['name'], '✓' if r.get('is_default') else ''))
        self.fill_combo(self.brew_user, self.users)
        self.fill_combo(self.feedback_user, self.users)
        self.fill_combo(self.brew_bean, self.beans, next((b['id'] for b in self.beans if b['is_default']), None))

    def build_brews(self):
        row = ttk.Frame(self.brew_tab)
        row.pack(fill='x')
        self.brew_recipe = self.combo(row, '配方', width=22)
        self.brew_user = self.combo(row, '用户', width=14)
        self.brew_bean = self.combo(row, '豆', width=16)
        self.brew_mode = self.combo(row, '模式', MODES, 7)
        row = ttk.Frame(self.brew_tab)
        row.pack(fill='x')
        self.source = self.combo(row, '来源', SOURCES, 7)
        self.source.set('BLE')
        ttk.Label(row, text='BLE 地址').pack(side='left', padx=5)
        self.address = ttk.Combobox(row, width=26)
        self.address.set(load().address)
        self.address.pack(side='left')
        self.scan_button = self.button(row, '扫描', self.scan)
        self.send_button = self.button(row, '下发 / 建档', self.begin_brew)
        self.cancel_button = self.button(row, '取消任务', self.cancel_brew)
        self.live = ttk.Label(row)
        self.live.pack(side='left', padx=5)
        row = ttk.Frame(self.brew_tab)
        row.pack(fill='x')
        self.button(row, '生成推荐', self.generate_recommendation)
        self.button(row, '确认推荐 / 建档', self.confirm_recommendation)
        self.prediction = ttk.Label(row)
        self.prediction.pack(side='left', padx=5)
        search = ttk.Frame(self.brew_tab)
        search.pack(fill='x')
        ttk.Label(search, text='编号').pack(side='left', padx=5)
        self.search = ttk.Entry(search, width=22)
        self.search.pack(side='left')
        self.button(search, '查找', self.find_brew)
        self.button(search, '全部', lambda: self.refresh_brews())
        self.manual_status = self.combo(search, '人工结果', ('完成', '已取消', '错误'), 8)
        self.button(search, '记录', self.record_manual)
        self.button(search, '删除', self.delete_brew)
        self.button(search, '曲线', lambda: self.open_curve(self.selected_id()))
        sections = ttk.Panedwindow(self.brew_tab,orient='vertical')
        sections.pack(fill='both',expand=True,pady=(8,0))
        records_panel,detail_panel,feedback_panel = (ttk.Frame(sections) for _ in range(3))
        for panel,weight in ((records_panel,2),(detail_panel,1),(feedback_panel,2)):
            sections.add(panel,weight=weight)
        def arrange(event=None):
            height=sections.winfo_height()
            if height>100:
                sections.sashpos(0,int(height*.34))
                sections.sashpos(1,int(height*.54))
        sections.bind('<Map>',lambda e: sections.after_idle(arrange))
        self.history = self.tree(records_panel, ('编号', '时间 UTC+8', '用户', '豆', '模式', '来源', '状态'), (150, 130, 85, 85, 50, 50, 100), 6)
        self.history.bind('<<TreeviewSelect>>', lambda e: self.guard(self.show_brew))
        self.detail = self.textbox(detail_panel, 4)
        row = ttk.Frame(feedback_panel)
        row.pack(fill='x')
        self.feedback_user = self.combo(row, '评价者', width=14)
        self.feedback_mode = self.combo(row, '模式', MODES, 7)
        self.feedback_user.bind('<<ComboboxSelected>>', lambda e: self.guard(self.load_feedback))
        self.scores = [self.combo(row, k, ('', *range(0 if i < 4 else 1, 5 if i < 4 else 6)), 3) for i, k in enumerate(('酸 0–4', '苦 0–4', '浓 0–4', '涩 0–4', '满意 1–5'))]
        row = ttk.Frame(feedback_panel)
        row.pack(fill='x')
        self.feedback_observation = self.combo(row, '评价', (), 16)
        self.feedback_observation.bind('<<ComboboxSelected>>', lambda e: self.guard(lambda: self.load_feedback(True)))
        ttk.Label(row, text='调整').pack(side='left', padx=5)
        self.directions = {k: self.combo(row, k, ('', '减少', '不变', '增加'), 6) for k in ('酸', '苦', '浓', '涩')}
        self.button(row, '保存反馈', self.save_feedback)
        self.feedback_tree = self.tree(feedback_panel, ('时间 UTC+8', '评价者', '模式', '酸', '苦', '浓', '涩', '满意', '调整'), (130, 85, 50, 35, 35, 35, 35, 45, 240), 4)

    def selected_id(self):
        selection = self.history.selection()
        if not selection:
            raise ValueError('请选择冲煮记录')
        return selection[0]

    def combo_id(self, combo, rows):
        i = combo.current()
        if not 0 <= i < len(rows):
            raise ValueError('请选择配方、用户或豆')
        return rows[i]['id']

    def scan(self):
        if self.runner.busy:
            raise ValueError('已有任务')
        self.scan_button.config(state='disabled')
        self.live.config(text='扫描中')
        self.runner.scan()

    def generate_recommendation(self):
        r = self.combo_id(self.brew_recipe, self.recipe_rows)
        u = self.combo_id(self.brew_user, self.users)
        b = self.combo_id(self.brew_bean, self.beans)
        mode = self.brew_mode.get()
        self.recommendation = recommend(self.store, r, u, b, mode)
        self.recommendation['context'] = (r, u, b, mode)
        rec = self.recommendation
        recipe = parse_recipe(rec['recipe_yaml'])
        parts = [f'{recipe.dose_g}g / {recipe.grind} / 1:{recipe.total_water_ml / recipe.dose_g:g}']
        for label, dim in zip(LABELS, DIMS):
            p = rec['prediction'][dim]
            parts.append(f"{label} {p['mean']:.1f} σ{p['sd']:.1f} ({p['brews']}次/{p['ratings']}评)" if p['brews'] else f'{label} — (0次)')
        self.prediction.config(text=' · '.join(parts))
        self.detail.config(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('1.0', rec['recipe_yaml'])
        self.detail.config(state='disabled')

    def confirm_recommendation(self):
        rec = self.recommendation
        context = (self.combo_id(self.brew_recipe, self.recipe_rows), self.combo_id(self.brew_user, self.users), self.combo_id(self.brew_bean, self.beans), self.brew_mode.get())
        if not rec or rec['context'] != context:
            raise ValueError('请重新生成推荐')
        if not messagebox.askyesno('推荐配方', '按推荐配方建档 / 下发？', parent=self.root):
            return
        id = self.begin_brew(rec['id'])
        if not id:
            return
        self.recommendation = None
        self.prediction.config(text='')

    def begin_brew(self, recommendation_id=None):
        if self.runner.busy:
            raise ValueError('已有任务')
        if self.dirty:
            raise ValueError('配方有未保存修改')
        r = self.combo_id(self.brew_recipe, self.recipe_rows)
        u = self.combo_id(self.brew_user, self.users)
        b = self.combo_id(self.brew_bean, self.beans)
        source = self.source.get()
        address = self.address.get().strip().split(' ', 1)[0]
        if source == 'BLE':
            if not address:
                raise ValueError('缺少 BLE 地址')
            if not messagebox.askyesno('下发配方', '下发选定配方？冲煮需在机器上确认。', parent=self.root):
                return
        id = self.store.create_brew(r, u, b, self.brew_mode.get(), source, recommendation_id)
        if source != '手动':
            self.runner.begin(id, source, address, self.store.one('brews', id)['recipe_yaml'])
        self.refresh_brews(id)
        return id

    def cancel_brew(self):
        if not self.runner.busy:
            raise ValueError('无活动任务')
        if messagebox.askyesno('取消任务', '请求取消当前任务？', parent=self.root):
            self.runner.cancel.set()

    def record_manual(self):
        id = self.selected_id()
        brew = self.store.one('brews', id)
        if brew['source'] != '手动':
            raise ValueError('仅限手动记录')
        status = {'完成': 'completed', '已取消': 'cancelled', '错误': 'error'}[self.manual_status.get()]
        if messagebox.askyesno('人工结果', f'记录为{self.manual_status.get()}？', parent=self.root):
            self.store.status(id, status, '人工记录')
            self.refresh_brews(id)

    def refresh_brews(self, selected=None, query=None):
        selected = selected or (self.history.selection() or [None])[0]
        rows = self.store.rows('SELECT * FROM brews' + (' WHERE id=?' if query else '') + ' ORDER BY created_at DESC,rowid DESC', (query,) if query else ())
        self.history.delete(*self.history.get_children())
        for r in rows:
            self.history.insert('', 'end', iid=r['id'], values=(self.store.brew_number(r['id']), display_time(r['created_at']), r['user_name'], r['bean_name'], mode_name(r['mode']), r['source'], STATUS[r['status']]))
        if selected and self.history.exists(selected):
            self.history.selection_set(selected)
            self.history.see(selected)
            self.show_brew()

    def find_brew(self):
        id = self.store.resolve_brew(self.search.get().strip())
        self.store.one('brews', id)
        self.refresh_brews(id, id)

    def show_brew(self):
        if not self.history.selection():
            return
        id = self.selected_id()
        r = self.store.one('brews', id)
        events = self.store.rows('SELECT * FROM events WHERE brew_id=? ORDER BY id', (id,))
        text = f"编号: {self.store.brew_number(id)}\n{r['source']} · {r['user_name']} · {r['bean_name']} · {mode_name(r['mode'])} · UTC+8\n" + '\n'.join(f"{display_time(e['at'])} {STATUS[e['status']]} {e['detail']}" for e in events) + '\n\n' + r['recipe_yaml']
        self.detail.config(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('1.0', text)
        self.detail.config(state='disabled')
        self.feedback_tree.delete(*self.feedback_tree.get_children())
        for f in self.store.rows('SELECT * FROM feedback WHERE brew_id=? AND rowid IN (SELECT MAX(rowid) FROM feedback GROUP BY brew_id,user_id,observation_id) ORDER BY at,rowid', (id,)):
            adjustment = ' '.join(k + v for k, v in json.loads(f['adjustments']).items())
            self.feedback_tree.insert('', 'end', values=(display_time(f['at']), f['user_name'], mode_name(f['mode']), *(f[k] if f[k] is not None else '' for k in ('acid', 'bitter', 'strength', 'astringent', 'liking')), adjustment))

        if self.feedback_brew != id:
            self.feedback_brew = id
            self.load_feedback()

    def load_feedback(self, preserve_observation=False):
        for c in (*self.scores, *self.directions.values()):
            c.set('')
        if not self.history.selection() or not self.users:
            return
        user = self.combo_id(self.feedback_user, self.users)
        self.feedback_context = (self.selected_id(), user)
        sensory_only=self.store.anonymous_feedback(self.selected_id(),user)
        for c in (self.scores[-1],*self.directions.values()):c.configure(state='disabled' if sensory_only else 'readonly')
        if not preserve_observation:
            self.feedback_observations = self.store.observations(self.selected_id(), user)
            self.feedback_observation['values'] = ['新评价'] + [f"{len(self.feedback_observations)-i} · {display_time(f['observed_at'])}" for i, f in enumerate(self.feedback_observations)]
            self.feedback_observation.current(1 if self.feedback_observations else 0)
        index = self.feedback_observation.current() - 1
        rows = [self.feedback_observations[index]] if index >= 0 else []
        self.feedback_observation_id = rows[0]['observation_id'] if rows else uuid.uuid4().hex
        if rows:
            f = rows[0]
            self.feedback_mode.set(f['mode'])
            for c, k in zip(self.scores, (*DIMS, 'liking')):
                c.set('' if f[k] is None else str(f[k]))
            for k, v in json.loads(f['adjustments']).items():
                self.directions[k].set(v)

    def save_feedback(self):
        id = self.selected_id()
        if id != self.feedback_brew:
            raise ValueError('反馈会话已变化')
        user = self.combo_id(self.feedback_user, self.users)
        if self.feedback_context != (id, user):
            raise ValueError('请重新选择评价者')
        scores = [score_value(c.get()) for c in self.scores]
        self.store.add_feedback(id, user, self.feedback_mode.get(), scores, {k: c.get() for k, c in self.directions.items() if c.get()}, self.feedback_observation_id)
        for c in (*self.scores, *self.directions.values()):
            c.set('')
        self.show_brew()
        self.load_feedback()

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == 'status':
                    _, id, status, detail = item
                    self.store.status(id, status, detail)
                    source = self.store.one('brews', id)['source']
                    self.live.config(text=f'{source} · {STATUS[status]}')
                    self.refresh_brews()
                elif item[0] == 'terminal_request':
                    _, request, bridge = item
                    bridge.send(self.terminal_service.handle(request))
                    if request.get('op') in ('confirm','feedback','cancel'):
                        self.refresh_brews()
                elif item[0] == 'telemetry':
                    self.store.add_telemetry(*item[1:])
                elif item[0] in ('devices', 'scan_error'):
                    self.scan_button.config(state='normal')
                    if item[0] == 'devices':
                        values = [f'{a} {n}' for a, n in item[1]]
                        self.address['values'] = values
                        if hasattr(self, 'compact'):
                            self.compact.devices(values)
                        if values:
                            self.address.current(0)
                        self.live.config(text=f'{len(values)} 台')
                    else:
                        self.live.config(text='扫描失败')
                        if hasattr(self, 'compact'):
                            self.compact.devices([])
                        messagebox.showerror('BLE', item[1], parent=self.root)
                elif item[0] == 'done':
                    self.refresh_brews()
        except queue.Empty:
            pass
        if self.terminal_bridge:
            self.terminal_status.config(text='终端已连接' if self.terminal_bridge.connected else '等待终端')
        if hasattr(self, 'compact'):
            self.compact.tick()
        self.send_button.config(state='disabled' if self.runner.busy else 'normal')
        self.cancel_button.config(state='normal' if self.runner.busy else 'disabled')
        self.poll_job = self.root.after(100, self.poll)

    def connect_terminal(self):
        from terminal_bridge import SerialBridge, TerminalService
        from serial.tools import list_ports
        ports=list(list_ports.comports())
        self.terminal_port['values']=[p.device for p in ports]
        port=self.terminal_port.get().strip()
        if not port:
            match=next((p.device for p in ports if p.vid==0x1a86),None)
            if not match:
                raise ValueError('未找到终端串口')
            port=match
            self.terminal_port.set(port)
        if self.terminal_bridge:
            self.terminal_bridge.close()
        self.terminal_service=TerminalService(self.store,self.runner,lambda:self.address.get())
        self.terminal_bridge=SerialBridge(port,self.q)

    def open_curve(self, brew_id):
        from brew_chart import BrewChart
        if not hasattr(self, 'brew_charts'):
            self.brew_charts = {}
        old = self.brew_charts.get(brew_id)
        if old and old.window.winfo_exists():
            self.desktop.show(self.desktop.chart_host,'冲煮记录')
            for chart in self.brew_charts.values():
                if chart.window.winfo_exists():chart.window.pack_forget()
            old.window.pack(fill='both',expand=True)
            old.window.lift()
            return
        self.desktop.show(self.desktop.chart_host,'冲煮记录')
        for chart in self.brew_charts.values():
            if chart.window.winfo_exists():chart.window.pack_forget()
        self.brew_charts[brew_id] = BrewChart(self, brew_id,self.desktop.chart_host)

    def open_learning(self):
        if hasattr(self, 'learning_view') and self.learning_view.window.winfo_exists():
            self.desktop.show(self.desktop.learning_host,'学习')
            self.learning_view.window.lift()
            self.learning_view.refresh()
            return
        from learning_view import LearningView
        self.desktop.show(self.desktop.learning_host,"学习")
        self.learning_view = LearningView(self,self.desktop.learning_host)

    def show_compact(self):
        self.desktop.show(self.desktop.home,'咖啡')
        self.compact.frame.pack(fill='both',expand=True)
        if self.compact.page == 'users':
            self.compact.users()

    def show_management(self):
        self.desktop.open('冲煮记录')

    def delete_brew(self):
        id = self.selected_id()
        if self.runner.busy and self.runner.brew_id == id:
            raise ValueError('请先结束冲煮任务')
        if messagebox.askyesno('删除', f'删除 {self.store.brew_number(id)} 及其反馈？', parent=self.root):
            self.store.delete_brew(id)
            self.recommendation = None
            self.prediction.config(text='')
            self.feedback_brew = None
            self.feedback_context = None
            self.detail.config(state='normal')
            self.detail.delete('1.0', 'end')
            self.detail.config(state='disabled')
            self.feedback_tree.delete(*self.feedback_tree.get_children())
            self.load_feedback()
            self.refresh_brews()

    def close(self):
        if not self.discard():
            return
        if self.runner.busy:
            if not messagebox.askyesno('退出', '停止监听并退出？机器不会自动取消，结果记为未知。', parent=self.root):
                return
            self.runner.stop.set()
            self.store.status(self.runner.brew_id, 'unknown', '程序退出；未确认机器结果')
        if hasattr(self, 'learning_view') and self.learning_view.window.winfo_exists():
            self.learning_view.close()
        for chart in getattr(self, 'brew_charts', {}).values():
            if chart.window.winfo_exists():
                chart.close()
        if self.terminal_bridge:
            self.terminal_bridge.close()
        self.desktop.close()
        self.root.after_cancel(self.poll_job)
        self.store.db.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=str(ROOT / 'data' / 'dialer.sqlite3'))
    parser.add_argument('--terminal-port')
    args = parser.parse_args()
    from pathlib import Path
    import msvcrt
    db_path = Path(args.db).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(str(db_path) + '.lock', 'a+b')
    lock.seek(0)
    if not lock.read(1):
        lock.write(b'0')
        lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lock.close()
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror('Dialer-In', '此数据库已打开', parent=root)
        root.destroy()
        return
    root = tk.Tk()
    try:
        App(root, db_path, args.terminal_port)
        root.after(0,lambda: root.attributes("-fullscreen",True))
        root.mainloop()
    finally:
        lock.close()


if __name__ == '__main__':
    main()

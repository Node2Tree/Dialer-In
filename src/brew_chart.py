import tkinter as tk
from tkinter import ttk

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg


class BrewChart:
    def __init__(self, app, brew_id, parent=None):
        self.app, self.brew_id = app, brew_id
        self.window = ttk.Frame(parent) if parent is not None else tk.Toplevel(app.root)
        if parent is not None:self.window.pack(fill='both',expand=True)
        else:
            self.window.title(app.store.brew_number(brew_id));self.window.geometry('720x420')
        ttk.Label(self.window,text=app.store.brew_number(brew_id),style='Title.TLabel').pack(anchor='w',pady=(0,12))
        self.figure = Figure(figsize=(7, 4), dpi=100, layout='constrained')
        self.axes = self.figure.add_subplot()
        self.axes.set_xlabel('s')
        self.axes.set_ylabel('g')
        self.axes.grid(alpha=.15)
        self.water, = self.axes.plot([], [], color='#ff8c32', label='注水')
        self.coffee, = self.axes.plot([], [], color='#e8eceb', label='杯中咖啡')
        self.axes.legend(prop={'family':'Microsoft YaHei'})
        self.canvas = FigureCanvasTkAgg(self.figure, master=self.window)
        self.canvas.get_tk_widget().pack(fill='both', expand=True)
        self.state = ttk.Label(self.window, padding=6)
        self.state.pack(fill='x')
        self.count = -1
        self.job = None
        if parent is None:self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()

    def refresh(self):
        if not self.window.winfo_exists():
            return
        rows = self.app.store.rows('SELECT * FROM telemetry WHERE brew_id=? ORDER BY elapsed,id', (self.brew_id,))
        if len(rows) != self.count:
            self.count = len(rows)
            for key, line in (('water_g', self.water), ('coffee_g', self.coffee)):
                points = [(r['elapsed'], r[key]) for r in rows if r[key] is not None]
                line.set_data([p[0] for p in points], [p[1] for p in points])
            self.axes.relim()
            self.axes.autoscale_view()
            self.canvas.draw_idle()
        self.state.config(text='' if rows else '无遥测记录')
        self.job = self.window.after(500, self.refresh)

    def close(self):
        if self.job:
            self.window.after_cancel(self.job)
        self.window.unbind('<MouseWheel>')
        self.window.unbind('<Destroy>')
        if self.canvas._idle_draw_id:
            self.canvas.get_tk_widget().after_cancel(self.canvas._idle_draw_id)
            self.canvas._idle_draw_id = None
        self.window.destroy()

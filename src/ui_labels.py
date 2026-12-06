from tkinter import ttk

MODE_NAMES = {'鉴定': '鉴赏模式', '口味': '享用模式', '鉴赏': '鉴赏模式', '享用': '享用模式'}


def mode_name(value):
    return MODE_NAMES.get(value, value)


class ModeCombobox(ttk.Combobox):
    def __init__(self, master, **kwargs):
        kwargs['values'] = ('鉴赏模式', '享用模式')
        super().__init__(master, **kwargs)

    def get(self):
        value = super().get()
        return {'鉴赏模式': '鉴定', '享用模式': '口味'}.get(value, value)

    def set(self, value):
        super().set(mode_name(value))

"""Bind a single active native context and revoke stale focus requests."""


from dft_agent.core.errors import InputError, require
from dft_agent.eda.store import Store


def provider(kind):
    if kind == "tessent":
        from dft_agent.eda import tessent as focus_drc

        return focus_drc
    if kind == "questa":
        from dft_agent.eda import questa as focus_wave

        return focus_wave
    raise InputError("不支持该工具。")


class Binding:
    """The interactive client retains at most one unconsumed token."""

    def __init__(self, ref):
        self.store = Store()
        self.record = self.store.read(ref)
        self.adapter = provider(self.record.kind)
        self.data = self.adapter.inspect(self.record.payload)
        self.token = None

    def check(self):
        """A valid request requires the same live process, registration and material."""
        require(self.store.read(self.record.id) == self.record, "现场登记已经变更。")
        if self.record.kind == "questa":
            self.adapter.check(self.record.payload)

    def prepare(self, target):
        self.revoke()
        self.adapter.validate(self.record.payload, target)
        self.token = self.store.prepare(self.record, target)
        return self.token

    def revoke(self):
        if self.token:
            self.store.revoke(self.token)
            self.token = None

"""Current process only, adapter 0 on this workstation. Returns bytes."""


def dxgi_usage(index=0):
    import ctypes as c
    import uuid

    ptr, u32 = c.c_void_p, c.c_uint32

    def check(hr):
        if hr < 0:
            raise OSError(f"DXGI HRESULT 0x{hr & 0xFFFFFFFF:08x}")

    def guid(value):
        return c.create_string_buffer(uuid.UUID(value).bytes_le, 16)

    def call(obj, slot, *types):
        table = c.cast(obj, c.POINTER(c.POINTER(ptr)))[0]
        return c.WINFUNCTYPE(c.c_long, ptr, *types)(table[slot])

    factory, adapter, adapter3 = ptr(), ptr(), ptr()
    create = c.WinDLL("dxgi").CreateDXGIFactory1
    create.argtypes = [ptr, c.POINTER(ptr)]
    create.restype = c.c_long
    try:
        check(create(guid("770aae78-f26f-4dba-a829-253c83d1b387"), c.byref(factory)))
        # IDXGIFactory::EnumAdapters, IUnknown::QueryInterface(IDXGIAdapter3)
        check(call(factory, 7, u32, ptr)(factory, index, c.byref(adapter)))
        check(
            call(adapter, 0, ptr, ptr)(
                adapter, guid("645967a4-1392-4310-a798-8053ce3e93fd"), c.byref(adapter3)
            )
        )
        # IDXGIAdapter3::QueryVideoMemoryInfo, node 0.
        query = call(adapter3, 14, u32, u32, ptr)
        values = {}
        for group, name in enumerate(("local", "nonlocal")):
            info = (c.c_uint64 * 4)()
            check(query(adapter3, 0, group, info))
            values[name] = info[1]  # CurrentUsage
            values[name + "_budget"] = info[0]
        return values
    finally:
        for obj in (adapter3, adapter, factory):
            if obj:
                call(obj, 2)(obj)  # IUnknown::Release

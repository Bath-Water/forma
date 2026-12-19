//! 临时探针：验证 ctypes 能否加载本 DLL。
#[no_mangle]
pub extern "C" fn forma_ping() -> i32 {
    42
}

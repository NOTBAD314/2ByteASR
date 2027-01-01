fn main() {
    println!("cargo:rerun-if-changed=src/driver.c");
    println!("cargo:rerun-if-changed=vendor/nvEncodeAPI.h");
    if std::env::var_os("CARGO_CFG_WINDOWS").is_some() {
        cc::Build::new()
            .include("vendor")
            .file("src/driver.c")
            .std("c11")
            .compile("tb_nvenc");
    }
}

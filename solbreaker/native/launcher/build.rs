use std::env;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo:rerun-if-changed=res/app.rc");
    println!("cargo:rerun-if-changed=res/app.manifest");
    println!("cargo:rerun-if-changed=../../assets/solbreaker.ico");

    let target = env::var("TARGET").unwrap_or_default();
    if !target.contains("windows") {
        return;
    }

    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR"));
    let res_obj = out_dir.join("app.res.o");
    let windres = env::var("WINDRES").unwrap_or_else(|_| {
        if target.contains("gnu") {
            "x86_64-w64-mingw32-windres".to_string()
        } else {
            "windres".to_string()
        }
    });

    let status = Command::new(&windres)
        .args(["res/app.rc", "-O", "coff", "-o"])
        .arg(&res_obj)
        .status();

    if let Ok(st) = status {
        if st.success() {
            println!("cargo:rustc-link-arg={}", res_obj.display());
        } else {
            println!("cargo:warning=windres failed with status {st}, building without embedded icon");
        }
    } else {
        println!("cargo:warning={windres} not found, building without embedded icon");
    }
}

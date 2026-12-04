local ok, mod = pcall(require, "./harness")
print("require ok", ok, type(mod))
if not ok then print(mod) end

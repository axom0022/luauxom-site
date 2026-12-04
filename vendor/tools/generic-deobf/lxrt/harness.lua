-- LuauXom generic dynamic harness (module form).
-- Usage: local run = require("./harness"); local report = run(source_string)
-- Runs a payload inside an isolated Luau sandbox with a Roblox-like surface,
-- capturing every string that is compiled with loadstring/load/dofile.
-- The captured strings are the deobfuscator's payload candidates; nothing is
-- executed outside this process and no external tool is involved.

-- Pristine builtins, captured before the sandbox surface is installed into the
-- real global table (forwarding our own wrappers through the globals would
-- recurse once that happens).
local base_setmetatable = setmetatable
local base_loadstring = loadstring
local base_pcall = pcall
local native_string, native_table = string, table
return function(__LX_SRC, __LX_TRACE_UNKNOWN, ...)

local strlog = {}
local seenlog = {}
local function note_string(v, tag)
  if type(v) ~= "string" or #v < 60 then return end
  if seenlog[v] then return end
  local n = math.min(#v, 4000)
  local printable = 0
  for i = 1, n do local b = string.byte(v, i)
    if b == 9 or b == 10 or b == 13 or (b >= 32 and b < 127) then printable += 1 end end
  if printable < n * 0.88 then return end
  local hits = 0
  for _, w in ipairs({"local ","function","return ","end","then","print("}) do
    if string.find(v, w, 1, true) then hits += 1 end end
  if hits < 2 then return end
  seenlog[v] = true
  strlog[#strlog+1] = { s = v, tag = tag, n = #v }
end

local captured = { loads = {}, prints = {}, errors = {}, http = {}, texts = {}, missing_attributes = {} }
local OUT = {}

local function looks_like_source(s)
  if type(s) ~= "string" or #s < 24 then return false end
  local n = math.min(#s, 8000)
  local printable = 0
  for i = 1, n do
    local b = string.byte(s, i)
    if b == 9 or b == 10 or b == 13 or (b >= 32 and b < 127) then printable += 1 end
  end
  if printable < n * 0.9 then return false end
  local hits = 0
  if s:find("%f[%a]local%f[%W]") then hits += 1 end
  if s:find("%f[%a]function%f[%W]") then hits += 1 end
  if s:find("%f[%a]return%f[%W]") then hits += 1 end
  if s:find("%f[%a]end%f[%W]") then hits += 1 end
  if s:find("%f[%a]then%f[%W]") then hits += 1 end
  if s:find("print%s*%(") then hits += 1 end
  return hits >= 2
end

-- ---------------------------------------------------------------- environment
local function stub(name)
  local t = {}
  local attrs, children = {}, {}
  local function child_stub(key)
    if children[key] == nil then children[key] = stub(name .. "." .. tostring(key)) end
    return children[key]
  end
  local mt = {}
  mt.__index = function(_, k)
    if type(k) == "number" then return nil end
    if type(k) ~= "string" then return nil end
    local child = name .. "." .. k
    if k == "GetService" or k == "FindService" then
      return function(_, n) return child_stub("service:" .. tostring(n)) end
    end
    if k == "WaitForChild" or k == "FindFirstChild" or k == "FindFirstChildOfClass"
        or k == "FindFirstChildWhichIsA" or k == "FindFirstAncestor" then
      return function(_, n) return child_stub(tostring(n or k)) end
    end
    if k == "GetAttribute" then
      return function(_, key)
        local value = attrs[key]
        if value == nil and #captured.missing_attributes < 80 then
          captured.missing_attributes[#captured.missing_attributes + 1] = name .. "." .. tostring(key)
        end
        return value
      end
    end
    if k == "SetAttribute" then return function(_, key, value) attrs[key] = value end end
    if k == "GetAttributes" then return function() return table.clone(attrs) end end
    if k == "Parent" then return nil end
    if k == "Name" then return name end
    if k == "PlaceId" or k == "GameId" or k == "UserId" or k == "AccountAge"
        or k == "Value" or k == "Health" or k == "WalkSpeed" or k == "Magnitude" then return 0 end
    if k == "Enabled" or k == "Visible" or k == "IsLoaded" then return true end
    if k == "CanCollide" or k == "IsStudio" or k == "IsRunning" then return false end
    if k == "GetChildren" or k == "GetDescendants" or k == "GetPlayers" then
      return function() return {} end
    end
    if k == "HttpGet" or k == "GetAsync" or k == "JSONEncode" then
      return function() return "{}" end
    end
    if k == "JSONDecode" then return function() return {} end end
    if k == "GenerateGUID" then return function() return "00000000-0000-0000-0000-000000000000" end end
    if k == "Connect" or k == "connect" or k == "Once" or k == "wait" or k == "Wait" then
      return function() return { Disconnect = function() end, disconnect = function() end } end
    end
    if k == "IsA" then return function(_, class_name) return class_name == name or class_name == "Instance" end end
    if k == "GetPropertyChangedSignal" or k == "GetAttributeChangedSignal" then
      return function(_, key) return child_stub("signal:" .. tostring(key)) end
    end
    if k == "IsLoaded" then return function() return true end end
    if k == "Pcall" then return function(f, ...) return pcall(f, ...) end end
    -- anything else: a chainable proxy that also behaves like a function
    if k == "ClassName" then return name end
    return stub(child)
  end
  mt.__call = function() return stub(name .. "()") end
  mt.__newindex = function(o, k, v) rawset(o, k, v) end
  mt.__tostring = function() return name end
  mt.__len = function() return 0 end
  mt.__add = function() return 0 end
  mt.__sub = function() return 0 end
  mt.__mul = function() return 0 end
  mt.__div = function() return 0 end
  mt.__mod = function() return 0 end
  mt.__pow = function() return 0 end
  mt.__unm = function() return 0 end
  mt.__lt = function() return false end
  mt.__le = function() return false end
  mt.__eq = function() return false end
  mt.__concat = function(a, b) return tostring(a) .. tostring(b) end
  return setmetatable(t, mt)
end

local env = {}
for k, v in pairs(_G) do env[k] = v end
-- Clone and guard allocation-heavy standard-library calls. A malformed loader
-- can otherwise ask Luau to materialize multi-gigabyte strings and kill the
-- worker before it can return a useful diagnostic. Normal-sized operations
-- remain byte-for-byte delegated to Luau's own implementations.
local MAX_ALLOC = tonumber(_G.__LX_MAX_STRING or 67108864) or 67108864
local safe_string, safe_table = {}, {}
for k, v in pairs(native_string) do safe_string[k] = v end
for k, v in pairs(native_table) do safe_table[k] = v end
safe_string.char = function(...)
  if select("#", ...) > MAX_ALLOC then error("generic harness: string.char output cap exceeded", 2) end
  return native_string.char(...)
end
safe_string.rep = function(s, n, sep)
  if type(s) == "string" and type(n) == "number" then
    local copies = math.max(0, math.floor(n))
    local total = #s * copies + (type(sep) == "string" and #sep * math.max(0, copies - 1) or 0)
    if total > MAX_ALLOC then error("generic harness: string.rep output cap exceeded", 2) end
  end
  return native_string.rep(s, n, sep)
end
safe_string.gsub = function(s, pattern, replacement, limit)
  if type(s) == "string" and type(replacement) == "string" and #s <= MAX_ALLOC then
    local count = 0
    native_string.gsub(s, pattern, function() count += 1; return "" end, limit)
    if #s + count * #replacement > MAX_ALLOC then
      error("generic harness: string.gsub output cap exceeded", 2)
    end
  end
  if type(s) == "string" and type(replacement) == "function" then
    local emitted = 0
    local function bounded(...)
      local value = replacement(...)
      local function account(v)
        if type(v) == "string" then emitted += #v
        elseif type(v) == "number" then emitted += 24 end
        if emitted + #s > MAX_ALLOC then error("generic harness: string.gsub output cap exceeded", 2) end
        return v
      end
      if select("#", value) > 1 then
        local out = table.pack(value)
        for i = 1, out.n do out[i] = account(out[i]) end
        return table.unpack(out, 1, out.n)
      end
      return account(value)
    end
    return native_string.gsub(s, pattern, bounded, limit)
  end
  return native_string.gsub(s, pattern, replacement, limit)
end
safe_string.format = function(fmt, ...)
  if type(fmt) == "string" then
    for width in fmt:gmatch("%%[-+ #0]*([0-9]+)") do
      if tonumber(width) and tonumber(width) > MAX_ALLOC then
        error("generic harness: string.format width cap exceeded", 2)
      end
    end
    for precision in fmt:gmatch("%%[-+ #0]*[0-9]*%.([0-9]+)") do
      if tonumber(precision) and tonumber(precision) > MAX_ALLOC then
        error("generic harness: string.format precision cap exceeded", 2)
      end
    end
  end
  local out = native_string.format(fmt, ...)
  if #out > MAX_ALLOC then error("generic harness: string.format output cap exceeded", 2) end
  return out
end
local function reject_huge_format(fmt, ceiling)
  if type(fmt) ~= "string" then return end
  local total = 0
  for digits in fmt:gmatch("(%d+)") do
    local n = tonumber(digits) or 0
    if n > ceiling then error("generic harness: string format field cap exceeded", 3) end
    total += n
    if total > ceiling then error("generic harness: string format field cap exceeded", 3) end
  end
end
if type(native_string.pack) == "function" then
  safe_string.pack = function(fmt, ...)
    reject_huge_format(fmt, MAX_ALLOC)
    local out = native_string.pack(fmt, ...)
    if #out > MAX_ALLOC then error("generic harness: string.pack output cap exceeded", 2) end
    return out
  end
end
if type(native_string.unpack) == "function" then
  safe_string.unpack = function(fmt, data, pos)
    reject_huge_format(fmt, 1000000)
    return native_string.unpack(fmt, data, pos)
  end
end
safe_table.concat = function(list, sep, first, last)
  sep = sep or ""
  if type(list) ~= "table" then return native_table.concat(list, sep, first, last) end
  first = first or 1; last = last or #list
  local count = math.max(0, last - first + 1)
  if count > 4000000 then error("generic harness: table.concat element cap exceeded", 2) end
  local estimate = math.max(0, count - 1) * #sep
  for i = first, last do
    local v = list[i]
    if type(v) == "string" then estimate += #v
    elseif type(v) == "number" then estimate += 24
    elseif v ~= nil then return native_table.concat(list, sep, first, last) end
    if estimate > MAX_ALLOC then error("generic harness: table.concat output cap exceeded", 2) end
  end
  return native_table.concat(list, sep, first, last)
end
safe_table.unpack = function(list, first, last)
  first = first or 1
  last = last or #list
  if last - first > 1000000 then error("generic harness: table.unpack element cap exceeded", 2) end
  return native_table.unpack(list, first, last)
end
if type(native_table.create) == "function" then
  safe_table.create = function(n, value)
    if type(n) == "number" and n > 4000000 then error("generic harness: table.create element cap exceeded", 2) end
    return native_table.create(n, value)
  end
end
if type(native_table.move) == "function" then
  safe_table.move = function(a, f, e, t, dst)
    if type(f) == "number" and type(e) == "number" and e - f > 4000000 then
      error("generic harness: table.move element cap exceeded", 2)
    end
    return native_table.move(a, f, e, t, dst)
  end
end
env.string, env.table = safe_string, safe_table
env.unpack = safe_table.unpack
env._G = env
env.game = stub("game")
env.Game = env.game
env.workspace = stub("Workspace")
env.Workspace = env.workspace
env.script = stub("Script")
env.plugin = stub("plugin")
env.Instance = { new = function(c) return stub(tostring(c)) end }
env.Enum = setmetatable({}, { __index = function(_, k)
  return setmetatable({}, { __index = function(_, n) return { Name = n, Value = 0, EnumType = k } end })
end })
env.wait = function() return 0 end
env.task = {
  wait = function() return 0 end,
  spawn = function(f, ...) if type(f) == "function" then pcall(f, ...) end end,
  defer = function(f, ...) if type(f) == "function" then pcall(f, ...) end end,
  delay = function() end,
}
env.spawn = function(f, ...) if type(f) == "function" then pcall(f, ...) end end
env.tick = function() return 0 end
env.time = env.tick
env.require = function(n) return stub("module:" .. tostring(n)) end
-- A small benign surface for common Gamesense-style menu scripts. These
-- functions are configuration declarations; returning a stable dummy handle
-- lets the script initialize without inventing a truthy proxy for every name.
local no_op = function() end
local zero = function() return 0 end
local false_value = function() return false end
env.client = setmetatable({
  exec = zero, set_event_callback = no_op, unset_event_callback = no_op,
  color_log = no_op, log = no_op, delay_call = no_op,
  userid_to_entindex = zero, screen_size = function() return 1920, 1080 end,
  eye_position = function() return 0, 0, 0 end,
  camera_angles = function() return 0, 0 end,
  trace_line = function() return 1, -1 end, trace_bullet = function() return 0, 0 end,
  latency = zero, fps = function() return 60 end,
}, { __index = function(_, k)
  if k == "is_alive" or k == "is_connected" or k == "is_in_game" then return false_value end
  if k == "system_time" then return function() return 0, 0, 0, 0, 0, 0 end end
  return no_op
end })
local function entity_call(name)
  if name == "get_local_player" or name == "get_player_from_userid" then return zero end
  if name == "get_players" or name == "get_all" then return function() return {} end end
  if name == "is_alive" or name == "is_enemy" or name == "is_dormant" then return false_value end
  if name == "get_prop" or name == "hitbox_position" then return function() return nil end end
  if name == "get_classname" or name == "get_player_name" then return function() return "" end end
  return no_op
end
env.entity = setmetatable({}, { __index = function(_, k) return entity_call(k) end })
env.globals = setmetatable({}, { __index = function(_, k)
  if k == "realtime" or k == "curtime" or k == "frametime" or k == "tickinterval" then return zero end
  if k == "tickcount" or k == "maxplayers" then return zero end
  if k == "mapname" then return function() return "" end end
  return zero
end })
env.renderer = setmetatable({}, { __index = function(_, k)
  if k == "screen_size" then return function() return 1920, 1080 end end
  if k == "world_to_screen" then return function() return nil end end
  return no_op
end })
env.database = setmetatable({}, { __index = function(_, k)
  if k == "read" then return function(_, default) return default end end
  return no_op
end })
env.plist = setmetatable({}, { __index = function(_, k)
  if k == "get" then return function() return nil end end
  return no_op
end })
env.ui = setmetatable({}, { __index = function(_, k)
  if k == "new_checkbox" or k == "new_combobox" or k == "new_hotkey"
      or k == "new_multiselect" or k == "new_slider" or k == "reference" then
    return zero
  end
  if k == "get" then return false_value end
  if k == "is_menu_open" then return false_value end
  return no_op
end })
do
  -- Use the runtime's own debug table (anti-tamper compares it against the real
  -- one), adding only the members a Roblox-flavoured checker expects.
  local d = {}
  local src = rawget(getfenv(0), "debug") or _G.debug or debug
  if type(src) == "table" then
    for k, v in pairs(src) do d[k] = v end
  end
  local function info()
    return { func = nil, source = "@payload", short_src = "@payload",
             currentline = 0, what = "Lua", name = "?", namewhat = "",
             linedefined = 0, lastlinedefined = 0, nups = 0, nparams = 0,
             isvararg = true }
  end
  if d.traceback == nil then d.traceback = function() return "stack traceback:" end end
  if d.info == nil then d.info = info end
  if d.getinfo == nil then d.getinfo = info end
  if d.sethook == nil then d.sethook = function() end end
  if d.gethook == nil then d.gethook = function() return nil, 0, 0 end end
  if d.getupvalue == nil then d.getupvalue = function() return nil, 0 end end
  if d.getupvalues == nil then d.getupvalues = function() return {} end end
  if d.setupvalue == nil then d.setupvalue = function() return nil end end
  if d.getlocal == nil then d.getlocal = function() return nil end end
  if d.getlocals == nil then d.getlocals = function() return 0 end end
  if d.getregistry == nil then d.getregistry = function() return {} end end
  if d.profilebegin == nil then d.profilebegin = function() end end
  if d.profileend == nil then d.profileend = function() return "" end end
  env.debug = d
end
env.typeof = env.typeof or function(v) return type(v) end
env.load = nil
env.dofile = nil
env.loadfile = nil
env.io = nil
env.getscriptbytecode = function() return "" end
env.decompile = function(s) return tostring(s) end
env.os = { time = os.time, clock = os.clock, date = os.date, getenv = function() return nil end }


-- --------------------------------------------------- unknown-global tracing
-- When a payload calls a global we do not model, that call is part of its
-- environment fingerprint (byte readers, string packers, arithmetic helpers).
-- Recording name + arguments recovers that contract directly from behaviour.
-- The call still succeeds so execution can proceed to the point where the real
-- program is compiled.
local unknown_calls = { n = 0, lookups = 0, log = {}, globals = {}, max = 400, cutoff = 80 }
local function make_tracer(path)
  local t
  local function call(...)
    unknown_calls.n = unknown_calls.n + 1
    if unknown_calls.n > unknown_calls.cutoff then return nil end
    if #unknown_calls.log < unknown_calls.max then
      local parts = {}
      local a = table.pack(...)
      for i = 1, math.min(a.n, 6) do
        local v = a[i]
        local tv = type(v)
        if tv == "string" then parts[#parts + 1] = string.format("%q", v):sub(1, 40)
        elseif tv == "table" then parts[#parts + 1] = "table"
        else parts[#parts + 1] = tostring(v) end
      end
      unknown_calls.log[#unknown_calls.log + 1] = path .. "\t" .. table.concat(parts, ",")
    end
    return 0
  end
  t = setmetatable({}, {
    __index = function(_, k)
      unknown_calls.lookups = unknown_calls.lookups + 1
      if unknown_calls.lookups > unknown_calls.cutoff then return nil end
      return make_tracer(path .. "." .. tostring(k))
    end,
    __call = call,
    __tostring = function() return path end,
    __len = function() return 0 end,
    __add = function() return 0 end,
    __sub = function() return 0 end,
    __mul = function() return 0 end,
    __concat = function(a, b) return tostring(a) .. tostring(b) end,
  })
  return t
end


-- ------------------------------------------------------------------ libraries
-- bit: LuaJIT's bit library, used by many obfuscator loaders for hashing.
local function _norm32(x)
  x = (x or 0) % 4294967296
  if x < 0 then x = x + 4294967296 end
  return math.floor(x)
end
local function _s32(x)
  x = _norm32(x)
  if x >= 2147483648 then x = x - 4294967296 end
  return x
end
local bitlib = {
  tobit = _s32,
  tohex = function(x, n) return string.format("%0" .. (n or 8) .. "x", _norm32(x)) end,
  bnot = function(x) return _s32(-1 - _norm32(x)) end,
  band = function(a, ...)
    local r = _norm32(a)
    for i = 1, select('#', ...) do
      local b = _norm32((select(i, ...)))
      local res, bit = 0, 1
      for _ = 1, 32 do
        if r % 2 == 1 and b % 2 == 1 then res = res + bit end
        r, b, bit = math.floor(r / 2), math.floor(b / 2), bit * 2
      end
      r = res
    end
    return _s32(r)
  end,
  bor = function(a, ...)
    local r = _norm32(a)
    for i = 1, select('#', ...) do
      local b = _norm32((select(i, ...)))
      local res, bit = 0, 1
      for _ = 1, 32 do
        if r % 2 == 1 or b % 2 == 1 then res = res + bit end
        r, b, bit = math.floor(r / 2), math.floor(b / 2), bit * 2
      end
      r = res
    end
    return _s32(r)
  end,
  bxor = function(a, ...)
    local r = _norm32(a)
    for i = 1, select('#', ...) do
      local b = _norm32((select(i, ...)))
      local res, bit = 0, 1
      for _ = 1, 32 do
        if r % 2 ~= b % 2 then res = res + bit end
        r, b, bit = math.floor(r / 2), math.floor(b / 2), bit * 2
      end
      r = res
    end
    return _s32(r)
  end,
  lshift = function(x, n) return _s32(_norm32(x) * 2 ^ (n % 32)) end,
  rshift = function(x, n) return _s32(math.floor(_norm32(x) / 2 ^ (n % 32))) end,
  arshift = function(x, n) return _s32(math.floor(_s32(x) / 2 ^ (n % 32))) end,
  rol = function(x, n) local v = _norm32(x) * 2 ^ (n % 32); return _s32(v + math.floor(v / 4294967296)) end,
  ror = function(x, n) local v = _norm32(x); local k = n % 32
    return _s32(math.floor(v / 2 ^ k) + (v % 2 ^ k) * 2 ^ (32 - k)) end,
  bswap = function(x)
    local v = _norm32(x)
    return _s32(math.floor(v / 16777216) + (math.floor(v / 65536) % 256) * 256
      + (math.floor(v / 256) % 256) * 65536 + (v % 256) * 16777216)
  end,
}
env.bit = bitlib
if bit32 == nil then env.bit32 = bitlib end

-- Common Roblox value constructors: obfuscators fingerprint these during their
-- environment check, so they must exist and behave like values.
local function make_value(kind, fields)
  local v = fields or {}
  local mt = {
    __tostring = function() return kind .. ".new(...)" end,
    __index = function(_, k)
      if k == "__type" or k == "Type" then return kind end
      return 0
    end,
    __add = function() return v end, __sub = function() return v end,
    __mul = function() return v end, __div = function() return v end,
    __unm = function() return v end, __lt = function() return false end,
    __le = function() return false end, __eq = function(a, b) return rawequal(a, b) end,
  }
  return setmetatable(v, mt)
end
for _, name in ipairs({ "Vector2", "Vector3", "Vector3int16", "Vector2int16", "Color3",
                        "UDim2", "UDim", "CFrame", "BrickColor", "Ray", "TweenInfo",
                        "NumberSequence", "NumberRange", "ColorSequence", "Rect", "Region3",
                        "RaycastParams", "OverlapParams", "Random", "DateTime" }) do
  if env[name] == nil then
    env[name] = {
      new = function(...) return make_value(name, { X = 0, Y = 0, Z = 0 }) end,
      fromRGB = function() return make_value(name, {}) end,
      fromHSV = function() return make_value(name, {}) end,
      fromHex = function() return make_value(name, {}) end,
    }
  end
end
env.getgenv = function() return g0 or env end
env.getrenv = env.getgenv
env.shared = env.shared or {}
env.getraw = rawget
env.setraw = rawset
env.getreg = function() return {} end
env.isreadonly = function() return false end
env.setreadonly = function() end
env.gethui = function() return stub("CoreGui") end
env.gethiddenproperty = function(_, key) return nil, false end
env.sethiddenproperty = function() end
env.cloneref = function(v) return v end

-- The real chunk environment: nested loadstring() calls inside the payload get a
-- fresh default environment, so a payload that fetches globals via getfenv(0)
-- would see none of the surface above.  Writing it into the actual global table
-- makes the whole sandbox consistent.
local g0
do
  local ok, t = pcall(getfenv, 0)
  if ok and type(t) == "table" then g0 = t end
end
if g0 then
  for k, v in pairs(env) do
    if k ~= "_G" then pcall(rawset, g0, k, v) end
  end
  pcall(rawset, g0, "_G", g0)
  -- fall back to a tracer for any global the sandbox does not model
  if __LX_TRACE_UNKNOWN then
    local mt = {}
    mt.__index = function(_, k)
      if type(k) ~= "string" then return nil end
      if __LX_TRACE_UNKNOWN == "names" then
        if #unknown_calls.globals < unknown_calls.max then unknown_calls.globals[#unknown_calls.globals + 1] = k end
        return nil
      end
      return make_tracer(k)
    end
    pcall(base_setmetatable, g0, mt)
    pcall(base_setmetatable, env, mt)
  end
end


-- ---------------------------------------------------------------- VM tracing
-- A virtual machine keeps its opcode implementations in a table (array part,
-- integer keys, all functions) and dispatches through it.  Observing that table
-- gives the instruction stream of ANY such VM without knowing its opcode names.
local dispatch = { tables = {}, calls = 0, log = {}, counts = {}, maxlog = 400 }
local function is_handler_table(t)
  if type(t) ~= "table" then return false end
  local n, allfn = 0, true
  for k, v in pairs(t) do
    if type(k) == "number" then
      n = n + 1
      if type(v) ~= "function" then allfn = false; break end
    end
  end
  return allfn and n >= 3
end
local function snapshot(a, depth)
  depth = depth or 1
  if type(a) ~= "table" then
    if type(a) == "string" then return string.format("%q", a):sub(1, 40) end
    return tostring(a)
  end
  local keys = {}
  for k in pairs(a) do keys[#keys + 1] = k end
  if #keys > 12 then
    table.sort(keys, function(x, y) return tostring(x) < tostring(y) end)
    local shown = {}
    for i = 1, 12 do shown[i] = tostring(keys[i]) end
    return "{" .. table.concat(shown, ",") .. ",...}"
  end
  local parts = {}
  for _, k in ipairs(keys) do
    local v = a[k]
    if type(v) == "table" then parts[#parts + 1] = tostring(k) .. "=t"
    elseif type(v) == "string" then parts[#parts + 1] = tostring(k) .. "=" .. string.format("%q", v):sub(1, 24)
    else parts[#parts + 1] = tostring(k) .. "=" .. tostring(v) end
  end
  return "{" .. table.concat(parts, " ") .. "}"
end

local function scan_tables(root, tag)
  local seen = {}
  local function walk(t, depth)
    if depth > 3 or type(t) ~= "table" or seen[t] then return end
    seen[t] = true
    if is_handler_table(t) then register_handler_table(t, tag) end
    for k, v in pairs(t) do
      if type(v) == "table" then walk(v, depth + 1) end
    end
  end
  walk(root, 0)
end

local real_setmetatable = base_setmetatable
local function wrapped_setmetatable(t, mt)
  if type(t) == "table" then
    local nfn, nn = 0, 0
    for k, v in pairs(t) do
      if type(k) == "number" then nn = nn + 1; if type(v) == "function" then nfn = nfn + 1 end end
    end
    if nn >= 3 and #dispatch.tables + #OUT < 60 then
      OUT[#OUT + 1] = string.format("SMT\t%d\t%d\t%d", nn, nfn, #dispatch.tables)
    end
  end
  register_handler_table(t, "setmetatable")
  return real_setmetatable(t, mt)
end
function register_handler_table(t, tag)
  if is_handler_table(t) and not rawget(t, "__lxtraced") then
    local id = #dispatch.tables + 1
    dispatch.tables[id] = t
    rawset(t, "__lxtraced", true)
    local names = {}
    for k, fn in pairs(t) do
      if type(k) == "number" then
        names[#names + 1] = k
        local wrapped = function(...)
          dispatch.calls = dispatch.calls + 1
          dispatch.counts[k] = (dispatch.counts[k] or 0) + 1
          if #dispatch.log < dispatch.maxlog then
            local a = table.pack(...)
            dispatch.log[#dispatch.log + 1] =
              string.format("%d\t%d\t%s", id, k, snapshot(a[1]))
          end
          return fn(...)
        end
        rawset(t, k, (function() local ok = pcall(rawset, t, k, wrapped); return wrapped end)())
      end
    end
    if tag == "setmetatable" then
      local nm = {}
      for k in pairs(t) do if type(k) ~= "number" then nm[#nm+1] = tostring(k) end end
      OUT[#OUT + 1] = "TBLKEYS\t" .. table.concat(nm, ",")
    end
    OUT[#OUT + 1] = string.format("DISPATCH\t%d\t%d\t%s", id, #names,
      (function() local ks = {} for _, k in ipairs(names) do ks[#ks+1] = k end
        table.sort(ks) return table.concat(ks, ",") end)())
  end
end
env.setmetatable = wrapped_setmetatable

local swallowed = {}

env.pcall = function(f, ...)
  local r = table.pack(pcall(f, ...))
  if not r[1] then captured.errors[#captured.errors + 1] = tostring(r[2]) end
  return table.unpack(r, 1, r.n)
end
env.xpcall = function(f, h, ...)
  local r = table.pack(pcall(f, ...))
  if not r[1] then captured.errors[#captured.errors + 1] = tostring(r[2]) end
  return table.unpack(r, 1, r.n)
end
env.print = function(...)
  local a = {}
  for i = 1, select('#', ...) do a[i] = tostring((select(i, ...))) end
  captured.prints[#captured.prints + 1] = table.concat(a, "\t")
end
env.warn = env.print

-- --------------------------------------------------- loadstring interception
local depth = 0
local captured_load_bytes = 0
local MAX_CAPTURED_LOAD_BYTES = 1000000
local function wrap_code(code, tag, compiled)
  if type(code) ~= "string" then return code end
  note_string(code, "loadstring")
  local sample_n = math.min(#code, 8000)
  local printable = 0
  for i = 1, sample_n do
    local b = string.byte(code, i)
    if b == 9 or b == 10 or b == 13 or (b >= 32 and b < 127) then printable += 1 end
  end
  local is_text = sample_n > 0 and printable / sample_n >= 0.92
  local looks = looks_like_source(code) or (compiled and is_text)
  local entry = { src = code, n = #code, looks = looks, tag = tag }
  captured.loads[#captured.loads + 1] = entry
  -- Preserve bounded opaque load arguments as evidence for generic decoders.
  -- This is diagnostic capture only; binary chunks are not treated as source.
  if #code <= 250000 and captured_load_bytes + #code <= MAX_CAPTURED_LOAD_BYTES then
    captured_load_bytes += #code
    print("<<<LXLOADHEX>>>" .. (code:gsub(".", function(c)
      return string.format("%02x", string.byte(c)) end)) .. "<<<ENDLXLOADHEX>>>")
  end
  if looks then
    captured.texts[#captured.texts + 1] = code
    -- (payload output already flushed through env.print)
    print("<<<LXSRCHEX>>>" .. (code:gsub(".", function(c)
      return string.format("%02x", string.byte(c)) end)) .. "<<<ENDLXSRCHEX>>>")
  end
  return code
end
local function pack_src(s)
  if type(s) == "string" then return s end
  if type(s) == "function" then
    local parts = {}
    while true do
      local c = s()
      if c == nil or c == "" then break end
      parts[#parts + 1] = c
    end
    return table.concat(parts)
  end
  return nil
end
local capture_load = function(s, ...)
  local code = pack_src(s)
  if type(code) ~= "string" then
    return nil, "loadstring: unsupported source type " .. type(s)
  end
  local ok, fn, err = pcall(base_loadstring, code, ...)
  if not ok then
    wrap_code(code, "loadstring", false)
    return nil, tostring(fn)
  end
  wrap_code(code, "loadstring", type(fn) == "function")
  return fn, err
end
env.loadstring = capture_load
env.load = capture_load
env.loadchunk = capture_load

-- ------------------------------------------------------------------ execution
local chunk = assert(loadstring(__LX_SRC or "", "@payload"))
setfenv(chunk, env)
if g0 then pcall(rawset, g0, "setmetatable", wrapped_setmetatable) end
-- The parent process enforces the wall-clock and address-space limits.
local ok, err = xpcall(chunk, function(e)
  local text = tostring(e)
  if debug and type(debug.traceback) == "function" then
    local success, trace = pcall(debug.traceback, text, 2)
    if success and type(trace) == "string" then return trace end
  end
  return text
end, ...)
if not ok and err == "yield across C-call boundary" then err = "payload yields" end
captured.ok, captured.err = ok, tostring(err)
if not ok then
  print("<<<LXTRACE>>>") print(tostring(err)) print("<<<ENDLXTRACE>>>")
end

-- ------------------------------------------------------------------- reporting
OUT[#OUT + 1] = "ok=" .. tostring(captured.ok)
if captured.err and captured.err ~= "nil" then OUT[#OUT + 1] = "err=" .. captured.err end
OUT[#OUT + 1] = "loads=" .. #captured.loads
for i, l in ipairs(captured.loads) do
  OUT[#OUT + 1] = string.format("L\t%d\t%d\t%s\t%s", i, l.n, l.looks and "src" or "bin", l.tag)
end
OUT[#OUT + 1] = "prints=" .. #captured.prints
for _, p in ipairs(captured.prints) do OUT[#OUT + 1] = "P\t" .. p end
OUT[#OUT + 1] = "strlog=" .. #strlog
for i, e in ipairs(strlog) do
  OUT[#OUT + 1] = string.format("S\t%d\t%d\t%s", i, e.n, e.tag)
  OUT[#OUT + 1] = e.s
  OUT[#OUT + 1] = "<<<ENDSTR>>>"
end
OUT[#OUT + 1] = string.format("DISPATCHCALLS\t%d\t%d", dispatch.calls, #dispatch.log)
for _, ln in ipairs(dispatch.log) do OUT[#OUT + 1] = "T\t" .. ln end
OUT[#OUT + 1] = "UNKNOWN\t" .. unknown_calls.n
for _, ln in ipairs(unknown_calls.log) do OUT[#OUT + 1] = "U\t" .. ln end
for _, attr in ipairs(captured.missing_attributes) do OUT[#OUT + 1] = "A\t" .. attr end
for _, name in ipairs(unknown_calls.globals) do OUT[#OUT + 1] = "M\t" .. name end
OUT[#OUT + 1] = "errors=" .. #captured.errors
for _, e in ipairs(captured.errors) do OUT[#OUT + 1] = "E\t" .. e end

return table.concat(OUT, "\n")
end

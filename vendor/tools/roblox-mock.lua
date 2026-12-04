-- LuauXom Site Roblox mock environment for loader recovery
local captured = { http = {}, loads = {}, warns = {}, prints = {}, key = nil }
local SCRIPT_KEY = _G.SCRIPT_KEY or ""
captured.key = SCRIPT_KEY

local function log_http(method, url, body, headers)
  table.insert(captured.http, { method = method or "GET", url = tostring(url), body = body, headers = headers })
end

local function fake_response(body, status)
  body = tostring(body or "")
  status = status or 200
  return {
    StatusCode = status, Status = status, Body = body, body = body,
    Headers = {}, headers = {}, Success = status >= 200 and status < 300,
  }
end

-- load pre-seeded HTTP responses if available
local _http_responses = {}
pcall(function()
  local p = rawget(_G, "SANDBOX_HTTP_RESPONSES")
  if type(p) == "string" and #p > 0 then
    local fh = io and io.open(p, "rb")
    if fh then
      local src = fh:read("*a"); fh:close()
      local fn = (loadstring or load)(src)
      if fn then
        local ok, t = pcall(fn)
        if ok and type(t) == "table" then _http_responses = t end
      end
    end
  end
end)

local function _lookup_response(url, method)
  method = tostring(method or "GET"):upper()
  url = tostring(url or "")
  for _, r in ipairs(_http_responses) do
    local ru = tostring(r.url or "")
    local rm = tostring(r.method or "GET"):upper()
    if ru == url and (rm == method or rm == "*") then return r end
  end
  for _, r in ipairs(_http_responses) do
    local ru = tostring(r.url or "")
    if ru ~= "" and url:find(ru, 1, true) then return r end
  end
  return nil
end

local function do_request(opts)
  if type(opts) == "string" then opts = { Url = opts } end
  opts = opts or {}
  local url = opts.Url or opts.url or ""
  local method = opts.Method or opts.method or "GET"
  local body = opts.Body or opts.body
  local headers = opts.Headers or opts.headers
  log_http(method, url, body, headers)
  local seeded = _lookup_response(url, method)
  if seeded then
    return fake_response(seeded.body or "", seeded.status or 200)
  end
  return fake_response("-- LuauXom mock: no network in sandbox", 0)
end

pcall(function() _G.request = do_request end)
pcall(function() _G.http_request = do_request end)
pcall(function() _G.syn = _G.syn or {} end)
_G.syn.request = do_request
pcall(function() _G.http = _G.http or {} end)
_G.http.request = do_request

pcall(function() _G.getgenv = function() return _G end end)
pcall(function() _G.getrenv = function() return _G end end)
pcall(function() _G.getfenv = function() return _G end end)
pcall(function() _G.setfenv = function(f, env) return f end end)
pcall(function() _G.identifyexecutor = function() return "LuauXomSandbox", "1.0" end end)
pcall(function() _G.getexecutorname = _G.identifyexecutor end)
pcall(function() _G.hookfunction = function(a,b) return a end end)
pcall(function() _G.hookmetamethod = function(obj, mm, fn) return fn end end)
pcall(function() _G.newcclosure = function(f) return f end end)
pcall(function() _G.checkcaller = function() return true end end)
pcall(function() _G.islclosure = function() return false end end)
pcall(function() _G.iscclosure = function() return true end end)
pcall(function() _G.setclipboard = function(s) end end)
pcall(function() _G.writefile = function(n,c) captured.last_write = {n=n,c=c} end end)
pcall(function() _G.readfile = function() return "" end end)
pcall(function() _G.isfile = function() return false end end)
pcall(function() _G.isfolder = function() return false end end)
pcall(function() _G.makefolder = function() end end)
pcall(function() _G.listfiles = function() return {} end end)

local old_loadstring = loadstring
pcall(function() _G.loadstring = function(src)
  table.insert(captured.loads, tostring(src))
  if old_loadstring then return old_loadstring(src) end
  return nil, "loadstring unavailable"
end end)

pcall(function() _G.print = function(...) local t={} for i=1,select('#',...) do t[i]=tostring(select(i,...)) end local s=table.concat(t,'\t') table.insert(captured.prints,s) end end)
pcall(function() _G.warn = function(...) local t={} for i=1,select('#',...) do t[i]=tostring(select(i,...)) end local s=table.concat(t,'\t') table.insert(captured.warns,s) end end)

-- Minimal Instance/game mock
local function make_instance(className, name)
  local obj = { ClassName = className, Name = name or className, Parent = nil, _children = {}, _props = {} }
  function obj:FindFirstChild(n) for _,c in ipairs(self._children) do if c.Name==n then return c end end return nil end
  function obj:WaitForChild(n) return self:FindFirstChild(n) or make_instance("Instance", n) end
  function obj:GetService(n) return self:FindFirstChild(n) or make_instance(n,n) end
  function obj:FindService(n) return self:GetService(n) end
  function obj:AddItem(n) end
  function obj:Destroy() end
  function obj:Clone() return make_instance(self.ClassName, self.Name) end
  function obj:IsA(c) return self.ClassName==c or c=="Instance" end
  function obj:Connect(fn) return { Disconnect=function() end, disconnect=function() end } end
  function obj:connect(fn) return obj:Connect(fn) end
  obj.Changed = { Connect=function() return {Disconnect=function() end} end }
  obj.ChildAdded = obj.Changed; obj.ChildRemoved = obj.Changed; obj.AncestryChanged = obj.Changed
  obj.RenderStepped = { Connect=function() return {Disconnect=function() end} end, Wait=function() end }
  obj.Heartbeat = obj.RenderStepped; obj.Stepped = obj.RenderStepped
  return setmetatable(obj, {
    __index = function(t,k)
      if k=="HttpGet" then return function(self, url) local r = do_request({Url=url, Method="GET"}); return r.Body end end
      if k=="HttpGetAsync" then return t.HttpGet end
      if k=="HttpPost" then return function(self,url,body) local r = do_request({Url=url, Method="POST", Body=body}); return r.Body end end
      if k=="HttpPostAsync" then return t.HttpPost end
      if k=="GetObjects" then return function() return {} end end
      if rawget(t,"_props")[k] ~= nil then return rawget(t,"_props")[k] end
      return make_instance("Instance", tostring(k))
    end,
    __newindex = function(t,k,v) rawget(t,"_props")[k]=v end
  })
end

local game = make_instance("DataModel","Game")
local Players = make_instance("Players","Players")
local LocalPlayer = make_instance("Player","LocalPlayer")
LocalPlayer.Kick = function() end
Players.LocalPlayer = LocalPlayer
Players.GetPlayers = function() return {LocalPlayer} end
game._children = {Players}
pcall(function() _G.game = game end)
pcall(function() _G.workspace = make_instance("Workspace","Workspace") end)
pcall(function() _G.script = make_instance("Script","Script") end)

-- task/wait
pcall(function() _G.task = _G.task or {} end)
_G.task.wait = function(t) return t or 0 end
_G.task.spawn = function(f,...) local ok,err=pcall(f,...) return ok end
_G.task.delay = function(t,f,...) return f end
pcall(function() _G.wait = _G.task.wait end)
pcall(function() _G.spawn = _G.task.spawn end)
pcall(function() _G.delay = _G.task.delay end)

-- bit/bit32
pcall(function() _G.bit32 = _G.bit32 or bit32 end)
pcall(function() _G.bit = _G.bit or bit32 end)

-- common libs / executor env
pcall(function() _G.Drawing = _G.Drawing or { new=function() return make_instance("Drawing") end } end)
pcall(function() _G.WebSocket = _G.WebSocket or { connect=function() return make_instance("WebSocket") end } end)
pcall(function() _G.crypt = _G.crypt or { base64encode=function(s) return s end, base64decode=function(s) return s end, generatebytes=function(n) return string.rep("\0",n or 16) end } end)
pcall(function() _G.base64 = _G.base64 or _G.crypt end)
pcall(function() _G.debug = _G.debug or debug end)
if type(_G.debug)=="table" then
  _G.debug.getinfo = _G.debug.getinfo or function() return {} end
  _G.debug.getconstant = _G.debug.getconstant or function() return nil end
  _G.debug.getconstants = _G.debug.getconstants or function() return {} end
  _G.debug.getupvalue = _G.debug.getupvalue or function() return nil end
  _G.debug.getupvalues = _G.debug.getupvalues or function() return {} end
  _G.debug.setupvalue = _G.debug.setupvalue or function() end
  _G.debug.setconstant = _G.debug.setconstant or function() end
  _G.debug.getproto = _G.debug.getproto or function() return function() end end
  _G.debug.getprotos = _G.debug.getprotos or function() return {} end
  _G.debug.getstack = _G.debug.getstack or function() return nil end
  _G.debug.setstack = _G.debug.setstack or function() end
end
pcall(function() _G.setreadonly = _G.setreadonly or function(t,r) return t end end)
pcall(function() _G.isreadonly = _G.isreadonly or function() return false end end)
pcall(function() _G.getrawmetatable = _G.getrawmetatable or function(t) return getmetatable(t) end end)
pcall(function() _G.setrawmetatable = _G.setrawmetatable or function(t,m) return setmetatable(t,m) end end)
pcall(function() _G.getnamecallmethod = _G.getnamecallmethod or function() return "" end end)
pcall(function() _G.setnamecallmethod = _G.setnamecallmethod or function() end end)
pcall(function() _G.cloneref = _G.cloneref or function(x) return x end end)
pcall(function() _G.clonefunction = _G.clonefunction or function(f) return f end end)
pcall(function() _G.getgc = _G.getgc or function() return {} end end)
pcall(function() _G.getloadedmodules = _G.getloadedmodules or function() return {} end end)
pcall(function() _G.getconnections = _G.getconnections or function() return {} end end)
pcall(function() _G.firesignal = _G.firesignal or function() end end)
pcall(function() _G.fireclickdetector = _G.fireclickdetector or function() end end)
pcall(function() _G.queue_on_teleport = _G.queue_on_teleport or function() end end)
pcall(function() _G.httprequest = _G.httprequest or do_request end)
pcall(function() _G.http_request = _G.http_request or do_request end)
pcall(function() _G.request = _G.request or do_request end)
pcall(function() _G.syn = _G.syn or {}; _G.syn.request = _G.syn.request or do_request end)
pcall(function() _G.fluxus = _G.fluxus or { request = do_request } end)
pcall(function() _G.krnl = _G.krnl or { request = do_request } end)
pcall(function() _G.http = _G.http or {}; _G.http.request = _G.http.request or do_request end)
pcall(function()
  local hs = game:GetService("HttpService")
  if hs and not hs.JSONEncode then
    hs.JSONEncode = function(self,t) return "{}" end
    hs.JSONDecode = function(self,s) return {} end
  end
end)
pcall(function() _G.LRM_IsUserPremium = true end)
pcall(function() _G.LRM_ScriptName = "LuauXom Sandbox" end)

pcall(function()
  local src
  if type(SANDBOX_TARGET) == "string" then
    local fh = io and io.open(SANDBOX_TARGET, "rb")
    if fh then src = fh:read("*a"); fh:close() end
  end
  if src and #src > 0 then
    local fn, err = (loadstring or load)(src, "@"..tostring(SANDBOX_TARGET))
    if fn then pcall(fn) end
  end
end)

-- output capture
local ok, json = pcall(function() return game:GetService("HttpService"):JSONEncode(captured) end)
if not ok then
  -- manual minimal json
  local parts = {}
  parts[#parts+1] = '{"http":['
  for i,h in ipairs(captured.http) do
    local u = tostring(h.url):gsub('\\','\\\\'):gsub('"','\\"')
    local m = tostring(h.method):gsub('"','\\"')
    parts[#parts+1] = (i>1 and ',' or '') .. '{"method":"'..m..'","url":"'..u..'"}'
  end
  parts[#parts+1] = '],"loads":'..tostring(#captured.loads)..',"warns":'..tostring(#captured.warns)..',"prints":'..tostring(#captured.prints)..'}'
  print("__LUAUXOM_CAPTURE__"..table.concat(parts).."__END__")
else
  print("__LUAUXOM_CAPTURE__"..tostring(json).."__END__")
end

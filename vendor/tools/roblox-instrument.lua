local __cap = {calls={}, news={}, sets={}, prints={}, next_id=0, meta={}, handlers={}}
local function __nid() __cap.next_id = __cap.next_id + 1; return __cap.next_id end
local __idmap = setmetatable({}, {__mode="k"})
local function __idof(t) return __idmap[t] end
local __cur_handler = nil
local function __tag(rec)
  if __cur_handler then rec.handler = __cur_handler end
  return rec
end
local Enum, Color3, Vector3, Vector2, UDim2, UDim, CFrame, BrickColor, Ray, TweenInfo, NumberSequence, NumberRange, ColorSequence, ColorSequenceKeypoint, NumberSequenceKeypoint, RaycastParams, OverlapParams, DateTime, Random

local function __sv(x, depth)
  depth = depth or 0
  local t=type(x)
  if t=="string" then return string.format("%q", x) end
  if t=="number" or t=="boolean" then return tostring(x) end
  if t=="nil" then return "nil" end
  if t=="function" then return "function(...) --[[TODO]] end" end
  if t=="table" then
    local ty=rawget(x,"__type")
    if ty=="Color3" then local r=rawget(x,"R") or 0; local g=rawget(x,"G") or 0; local b=rawget(x,"B") or 0; return string.format("Color3.new(%s, %s, %s)", tostring(r), tostring(g), tostring(b)) end
    if ty=="Vector3" then return string.format("Vector3.new(%s, %s, %s)", tostring(x.X or 0), tostring(x.Y or 0), tostring(x.Z or 0)) end
    if ty=="Vector2" then return string.format("Vector2.new(%s, %s)", tostring(x.X or 0), tostring(x.Y or 0)) end
    if ty=="UDim2" then return string.format("UDim2.new(%s, %s, %s, %s)", tostring(rawget(x,"a") or 0), tostring(rawget(x,"b") or 0), tostring(rawget(x,"c") or 0), tostring(rawget(x,"d") or 0)) end
    if ty=="UDim" then return string.format("UDim.new(%s, %s)", tostring(rawget(x,"s") or 0), tostring(rawget(x,"o") or 0)) end
    if ty=="CFrame" then return "CFrame.new()" end
    if ty=="TweenInfo" then return "TweenInfo.new()" end
    if ty=="NumberSequence" or ty=="NumberRange" or ty=="ColorSequence" or ty=="ColorSequenceKeypoint" or ty=="NumberSequenceKeypoint" or ty=="RaycastParams" or ty=="OverlapParams" or ty=="DateTime" or ty=="Random" or ty=="Ray" or ty=="BrickColor" then return ty..".new()" end
    local id=__idof(x)
    if id then return "__INST_"..id end
    local n=rawget(x,"_n")
    if type(n)=="string" and n:match("^Enum%.") then return n end
    if type(n)=="string" then return n end
    if depth>2 then return "{...}" end
    local parts={}
    local i=1
    for k,v in pairs(x) do
      if i>8 then parts[#parts+1]="..."; break end
      parts[#parts+1]="["..__sv(k,depth+1).."]="..__sv(v,depth+1)
      i=i+1
    end
    return "{"..table.concat(parts,", ").."}"
  end
  if t=="userdata" then return "nil --[[userdata]]" end
  return tostring(x)
end

local function __stub(name, id, parent_id, prop)
  local t = {_n=name, _id=id or __nid(), _pid=parent_id, _prop=prop}
  __idmap[t]=t._id
  __cap.meta[t._id] = {name=name, parent=parent_id, prop=prop}
  return setmetatable(t, {
    __index=function(self,k)
      if k=="_n" then return rawget(self,"_n") end
      if k=="_id" then return rawget(self,"_id") end
      local kn=tostring(k)
      if k=="Name" or k=="ClassName" then return name end
      if k=="GetService" or k=="FindService" or k=="getService" or k=="FindFirstChildWhichIsA" or k=="GetPropertyChangedSignal" then
        return function(_,n2) local s=__stub(tostring(n2 or kn)); local rec={id=t._id,obj=name,method=kn,args={tostring(n2)},ret="stub",ret_id=s._id,ret_name=s._n}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return s end
      end
      if k=="Connect" or k=="connect" or k=="Once" then
        return function(_,fn)
          local hid=__nid(); local hrec={hid=hid,id=t._id,obj=name,method=kn,args={type(fn)=="function" and "function" or type(fn)}}; __cap.handlers[#__cap.handlers+1]=hrec
          local rec={id=t._id,obj=name,method=kn,args={type(fn)=="function" and "function" or type(fn)},ret="connection",handler_id=hid}; __tag(rec); __cap.calls[#__cap.calls+1]=rec
          if type(fn)=="function" then
            local prev=__cur_handler; __cur_handler=hid
            local function hasTrace()
              for i=#__cap.calls,1,-1 do local c=__cap.calls[i]; if c.handler==hid then return true end end
              for i=#__cap.sets,1,-1 do local s=__cap.sets[i]; if s.handler==hid then return true end end
              return false
            end
            local function run_with_args(...)
              return pcall(fn,...)
            end
            local ev=kn or ""
            local mockInput = {UserInputType=Enum.UserInputType.MouseButton1, UserInputState=Enum.UserInputState.Begin, Position=Vector3.new(0,0,0), Delta=Vector3.new(0,0,0), KeyCode=Enum.KeyCode.Unknown}
            local mockPlayer = __stub("Players.LocalPlayer")
            local mockChar = __stub("Players.LocalPlayer.Character")
            local mockHum = __stub("Humanoid")
            rawset(mockChar, "FindFirstChildOfClass", function(_,cn) if cn=="Humanoid" then return mockHum end return __stub(tostring(cn)) end)
            rawset(mockChar, "FindFirstChild", function(_,n) return __stub(tostring(n or "Instance")) end)
            rawset(mockChar, "Name", "Character")
            local tried=false
            if ev:match("InputBegan") or ev:match("InputEnded") or ev:match("InputChanged") then
              run_with_args(mockInput); tried=true
            elseif ev:match("MouseButton1Click") or ev:match("Activated") then
              run_with_args(); tried=true
            elseif ev:match("MouseButton1Down") or ev:match("MouseButton1Up") or ev:match("MouseButton2Click") then
              run_with_args(0,0); tried=true
            elseif ev:match("CharacterAdded") then
              run_with_args(mockChar); tried=true
            elseif ev:match("PlayerAdded") or ev:match("PlayerRemoving") then
              run_with_args(mockPlayer); tried=true
            elseif ev:match("Heartbeat") or ev:match("RenderStepped") or ev:match("Stepped") then
              run_with_args(0.016); tried=true
            elseif ev:match("Touched") then
              run_with_args(__stub("Part")); tried=true
            elseif ev:match("ChildAdded") or ev:match("DescendantAdded") then
              run_with_args(__stub("Instance")); tried=true
            else
              run_with_args(); tried=true
            end
            if tried and not hasTrace() then
              pcall(fn)
            end
            __cur_handler=prev
          end
          return {Disconnect=function() end,disconnect=function() end,Connected=true}
        end
      end
      if k=="WaitForChild" or k=="FindFirstChild" or k=="FindFirstChildOfClass" or k=="findFirstChild" then
        return function(_,n2) local s=__stub(tostring(n2 or "Instance")); local rec={id=t._id,obj=name,method=kn,args={tostring(n2)},ret_id=s._id,ret_name=s._n}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return s end
      end
      if k=="GetChildren" or k=="GetDescendants" or k=="GetPlayers" or k=="children" or k=="GetTags" then return function() return {} end end
      if k=="Destroy" or k=="Remove" or k=="Kick" or k=="ClearAllChildren" then return function(...) local a={} for i=1,select('#',...) do a[i]=__sv(select(i,...),1) end; local rec={id=t._id,obj=name,method=kn,args=a}; __tag(rec); __cap.calls[#__cap.calls+1]=rec end end
      if k=="IsA" then return function(_,cn) return cn==name end end
      if k=="Clone" then return function() local s=__stub(name); local rec={id=t._id,obj=name,method="Clone",args={},ret_id=s._id,ret_name=s._n}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return s end end
      if k=="FireServer" or k=="InvokeServer" or k=="FireClient" or k=="InvokeClient" or k=="Fire" or k=="Invoke" then
        return function(_,...) local a={} for i=1,select('#',...) do a[i]=__sv(select(i,...),1) end; local rec={id=t._id,obj=name,method=kn,args=a}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return nil end
      end
      if k=="Create" and name=="TweenService" then
        return function(_,obj,info,props) local a={__sv(obj,1),__sv(info,1),__sv(props,2)}; local s=__stub("Tween"); local rec={id=t._id,obj=name,method="Create",args=a,ret_id=s._id,ret_name=s._n}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return s end
      end
      if k=="GetPropertyChangedSignal" then
        return function(_,prop) local s=__stub(name..".GetPropertyChangedSignal("..tostring(prop)..")", nil, t._id, "GetPropertyChangedSignal"); local rec={id=t._id,obj=name,method=kn,args={tostring(prop)},ret_id=s._id,ret_name=s._n}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return s end
      end
      if k=="SetAttribute" or k=="GetAttribute" then
        return function(_,...) local a={} for i=1,select('#',...) do a[i]=__sv(select(i,...),1) end; local rec={id=t._id,obj=name,method=kn,args=a}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return nil end
      end
      -- generic method/child access
      local child=__stub(name.."."..kn, nil, t._id, kn)
      return child
    end,
    __newindex=function(self,k,v)
      local rec={id=t._id,obj=name,prop=tostring(k),value=__sv(v,2),raw_type=type(v)}; __tag(rec); __cap.sets[#__cap.sets+1]=rec
      rawset(self,k,v)
    end,
    __call=function(_,...) local a={} for i=1,select('#',...) do a[i]=__sv(select(i,...),1) end; local rec={id=t._id,obj=name,method="__call",args=a}; __tag(rec); __cap.calls[#__cap.calls+1]=rec; return __stub(name.."()") end,
    __tostring=function() return name end,
    __len=function() return 0 end,
    __concat=function(a,b) return tostring(a)..tostring(b) end
  })
end

local game = __stub("game")
local Game = game
local workspace = __stub("workspace")
local Workspace = workspace
local script = __stub("script")
local Instance = {new=function(c) local s=__stub(tostring(c)); __cap.news[#__cap.news+1]={class=tostring(c),id=s._id}; return s end}
local task = {wait=function(n) return n or 0 end, spawn=function(f,...) pcall(f,...) end, delay=function(n,f,...) pcall(f,...) end, defer=function(f,...) pcall(f,...) end}
local wait = function(n) return n or 0 end
local spawn = function(f,...) pcall(f,...) end
local delay = function(n,f,...) pcall(f,...) end
local typeof = typeof or function(x) local t=type(x) if t=="table" and rawget(x,"__type") then return rawget(x,"__type") end return t end
local __enum_cache = {}
Enum = setmetatable({},{
  __index=function(_,k)
    local key="Enum."..tostring(k)
    if not __enum_cache[key] then
      __enum_cache[key]=setmetatable({_n=key,_id=__nid(),_enum=true},{
        __index=function(self,k2)
          local k2s="Enum."..tostring(k).."."..tostring(k2)
          if not __enum_cache[k2s] then __enum_cache[k2s]=__stub(k2s) end
          return __enum_cache[k2s]
        end,
        __tostring=function() return key end,
        __eq=function(a,b) return tostring(a)==tostring(b) end
      })
      __idmap[__enum_cache[key]]=__enum_cache[key]._id
      __cap.meta[__enum_cache[key]._id]={name=key}
    end
    return __enum_cache[key]
  end
})
Color3 = {new=function(r,g,b) return {__type="Color3",R=r or 0,G=g or 0,B=b or 0} end, fromRGB=function(r,g,b) return {__type="Color3",R=(r or 0)/255,G=(g or 0)/255,B=(b or 0)/255} end, fromHSV=function(...) return {__type="Color3",R=0,G=0,B=0} end}
Vector3 = setmetatable({new=function(x,y,z) return setmetatable({X=x or 0,Y=y or 0,Z=z or 0,__type="Vector3"},{__index=function() return 0 end,__tostring=function(self) return string.format("Vector3.new(%s, %s, %s)",self.X,self.Y,self.Z) end}) end, zero={X=0,Y=0,Z=0,__type="Vector3"}},{__index=function() return function() return {X=0,Y=0,Z=0,__type="Vector3"} end end})
Vector2 = {new=function(x,y) return {X=x or 0,Y=y or 0,__type="Vector2"} end}
UDim2 = {new=function(a,b,c,d) return {__type="UDim2",a=a or 0,b=b or 0,c=c or 0,d=d or 0} end, fromScale=function(x,y) return {__type="UDim2",a=x or 0,b=0,c=y or 0,d=0} end, fromOffset=function(x,y) return {__type="UDim2",a=0,b=x or 0,c=0,d=y or 0} end}
UDim = {new=function(s,o) return {__type="UDim",s=s or 0,o=o or 0} end}
CFrame = setmetatable({new=function(...) return {__type="CFrame"} end},{__index=function() return function() return {__type="CFrame"} end end})
BrickColor = {new=function(...) return {__type="BrickColor"} end, Random=function() return {__type="BrickColor"} end}
Ray = {new=function(...) return {__type="Ray"} end}
TweenInfo = {new=function(...) return {__type="TweenInfo"} end}
NumberSequence = {new=function(...) return {__type="NumberSequence"} end}
NumberRange = {new=function(...) return {__type="NumberRange"} end}
ColorSequence = {new=function(...) return {__type="ColorSequence"} end}
ColorSequenceKeypoint = {new=function(...) return {__type="ColorSequenceKeypoint"} end}
NumberSequenceKeypoint = {new=function(...) return {__type="NumberSequenceKeypoint"} end}
RaycastParams = {new=function(...) return {__type="RaycastParams"} end}
OverlapParams = {new=function(...) return {__type="OverlapParams"} end}
DateTime = {now=function() return {__type="DateTime", UnixTimestamp=0, UnixTimestampMillis=0} end, fromUnixTimestamp=function(t) return {__type="DateTime", UnixTimestamp=t or 0} end}
Random = {new=function(...) local r={__type="Random"}; return setmetatable(r,{__index=function() return function() return 0 end end}) end}
local warn = function(...) local a={} for i=1,select('#',...) do a[i]=tostring(select(i,...)) end __cap.prints[#__cap.prints+1]="[warn] "..table.concat(a,"\t") end
local tick = os.clock
local time = os.clock
local __old_getfenv = getfenv
local __env_overlay = {game=game,Game=Game,workspace=workspace,Workspace=Workspace,script=script,Instance=Instance,task=task,wait=wait,spawn=spawn,delay=delay,typeof=typeof,Enum=Enum,Color3=Color3,Vector3=Vector3,Vector2=Vector2,UDim2=UDim2,UDim=UDim,CFrame=CFrame,BrickColor=BrickColor,Ray=Ray,TweenInfo=TweenInfo,NumberSequence=NumberSequence,NumberRange=NumberRange,ColorSequence=ColorSequence,ColorSequenceKeypoint=ColorSequenceKeypoint,NumberSequenceKeypoint=NumberSequenceKeypoint,RaycastParams=RaycastParams,OverlapParams=OverlapParams,DateTime=DateTime,Random=Random,warn=warn,tick=tick,time=time}
local getfenv = function(l) local e = __old_getfenv and __old_getfenv(l) or _G; return setmetatable(__env_overlay, {__index=e}) end
local setfenv = function(f,e) return f end
local __old_print = print
local __new_print = function(...) local a={} for i=1,select('#',...) do a[i]=tostring(select(i,...)) end __cap.prints[#__cap.prints+1]=table.concat(a,"\t"); return __old_print(...) end
pcall(function() print = __new_print end)
pcall(function() rawset(_G,"__LUAUXOM_ROBLOX_CAP",__cap) end)

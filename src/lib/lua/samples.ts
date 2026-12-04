export interface Sample {
  id: string;
  label: string;
  family: string;
  real?: boolean;
  code?: string;
  url?: string;
  source?: string;
}

const BUILTIN: Sample[] = [
  {
    id: "prometheus-builtin",
    label: "Prometheus small example",
    family: "Prometheus",
    code: `return(function(...)
local IlIllIlIlIlIlIlIlIlIlIl=string.char;local t={72,101,108,108,111,44,32,119,111,114,108,100,33}
local function dec(t)local r={}for i=1,#t do r[i]=IlIllIlIlIlIlIlIlIlIlIl(t[i]) end return table.concat(r) end
print(dec(t))
end)(...)`,
  },
  {
    id: "moonsec-builtin",
    label: "MoonSec V3 small example",
    family: "MoonSec",
    code: `--[[ This file was protected with MoonSec V3 ]]
return(function(l,IlllIIlIlllIll,IlllIIlIlllIIl)local lIlllIIlIlllIll=string.char;local IIlllIIlIlllIll=string.byte;local lllllIIlIlllIll=string.sub;local IllllIIlIlllIll=table.concat;local lIIllIIlIlllIll=math.floor;local function IllIlIIlIlllIll(IlllIIlIlllIll)
local lIlllIIlIlllIIl={}for IlllIIlIlllIlll=1,#IlllIIlIlllIll,1 do lIlllIIlIlllIIl[IlllIIlIlllIlll]=lIlllIIlIlllIll(IIlllIIlIlllIll(lllllIIlIlllIll(IlllIIlIlllIll,IlllIIlIlllIlll,IlllIIlIlllIlll))-37) end
return IllllIIlIlllIll(lIlllIIlIlllIIl) end
print(IllIlIIlIlllIll("\\109\\138\\145\\145\\148\\081\\069\\156\\148\\151\\145\\137\\070"))
end)(...)`,
  },
  {
    id: "luraph-builtin",
    label: "Luraph small example",
    family: "Luraph",
    code: `--[[ Luraph Obfuscator ]]
return(function(...)
local LP_1="LPH-";local LPH_ENCRYPTED="3F2A1B4C5D6E"
local bit32_bxor=bit32 and bit32.bxor or function(a,b) return a~b end
local function decode(s,k)local r={}for i=1,#s do r[i]=string.char(bit32_bxor(string.byte(s,i),k)) end return table.concat(r) end
print(decode("\\27\\10\\3\\3\\22\\73\\107\\22\\10\\3\\1",111))
end)(...)`,
  },
  {
    id: "luaobf-builtin",
    label: "LuaObfuscator small example",
    family: "LuaObfuscator",
    code: `--[[ Obfuscated with LuaObfuscator.com ]]
local v0=string.char;local v1=string.byte;local v2=string.sub;local v3=bit32 or bit;local v4=v3.bxor;local v5=table.concat;local v6=table.insert;
local function v7(v8,v9)local v10={};for v11=1,#v8 do v6(v10,v0(v4(v1(v2(v8,v11,v11)),v9)));end return v5(v10);end
print(v7("\\39\\43\\45\\45\\44\\91\\83\\44\\43\\45\\47",107));`,
  },
  {
    id: "clean-builtin",
    label: "Clean readable script",
    family: "Clean",
    code: `local Players = game:GetService("Players")
local player = Players.LocalPlayer

local function greet(name)
    return "Hello, " .. name .. "!"
end

print(greet(player and player.Name or "world"))`,
  },
];

let REAL_SAMPLES: Sample[] = [];
let loaded = false;
let loadPromise: Promise<void> | null = null;

async function ensureLoaded() {
  if (loaded) return;
  if (loadPromise) return loadPromise;
  loadPromise = (async () => {
    try {
      const res = await fetch("/samples/manifest.json");
      if (!res.ok) { loaded = true; return; }
      const manifest = await res.json();
      REAL_SAMPLES = (manifest as any[]).map((m, i) => ({
        id: m.id ? String(m.id) : `real-${i}-${m.name}`,
        label: `${m.obf} - ${m.name}`,
        family: m.obf,
        real: true,
        url: m.path,
        source: m.source,
      }));
    } catch {}
    loaded = true;
  })();
  return loadPromise;
}

export async function getSamples(): Promise<Sample[]> {
  await ensureLoaded();
  return [...BUILTIN, ...REAL_SAMPLES];
}

export const SAMPLES: Sample[] = BUILTIN; // initial sync fallback

export function getSample(id: string): Sample | undefined {
  return [...BUILTIN, ...REAL_SAMPLES].find((s) => s.id === id) || BUILTIN.find(s => s.id.includes(id)) || BUILTIN[0];
}

export async function loadSampleCode(sample: Sample | undefined): Promise<string> {
  if (!sample) return "";
  if (sample.code) return sample.code;
  if (sample.url) {
    const res = await fetch(sample.url);
    if (!res.ok) throw new Error(`Failed to load sample (${res.status})`);
    return await res.text();
  }
  return "";
}

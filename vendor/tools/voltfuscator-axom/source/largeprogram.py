import hashlib
from collections import deque
from luaast import walk
from programdecode import programerror, parseprototype, decodesuccessorchain
from containerprobe import probecontainers, sourcemanifests
from prototypedirectory import ticketcodeccandidates, recoverchildsections
from handlerir import opcodecatalog
from semanticedges import cursorabi, handlertargets

class largegraphdecoder:

    def __init__(self, tree):
        self.tree = tree
        manifests = [m for m, seed, blob in sourcemanifests(tree) if not any((v == [-2] for d in m.values() for v in d['slots'].values()))]
        if len(manifests) != 1:
            raise programerror('large fast-callback manifest ambiguous')
        self.manifest = manifests[0]
        choices = []
        for vm in opcodecatalog(tree):
            if not set(self.manifest) <= {h['opcode'] for h in vm['handlers']}:
                continue
            for f in walk(tree):
                if f.tag != 'function' or len(f['params']) != 8 or (not any((x.tag == 'var' and x.get('binding') == vm['selector_binding'] for x in walk(f)))):
                    continue
                try:
                    abi = cursorabi(f, vm['selector_binding'])
                except programerror:
                    continue
                choices.append((vm, f, abi))
        if len(choices) != 1:
            raise programerror('large source cursor ABI ambiguous')
        vm, self.function, self.abi = choices[0]
        self.handlers = {h['opcode']: h for h in vm['handlers']}
        self.codecs = ticketcodeccandidates(tree)
        self.blobs = {x['value'] for x in walk(tree) if x.tag == 'lit' and isinstance(x['value'], bytes) and (len(x['value']) > 256) and all((33 <= b <= 117 for b in x['value']))}

    def targets(self, block):
        op = block['instructions'][0]['opcode']
        if op not in self.handlers:
            raise programerror('unrecognized source opcode ' + str(op))
        manifest = self.manifest.get(op, {'slots': {}, 'operand_bias': 0, 'auxiliary_bias': 0})
        return handlertargets(block, manifest, self.handlers[op], self.abi)

    def blocks(self, program):
        p = program['prototype']
        values = decodesuccessorchain(p, program['header'], {}, targetresolver=self.targets)
        program.update(zip(('decoded_blocks', 'recovered_edges', 'unresolved_edges', 'undecoded_block_pcs'), values))
        for b in program['decoded_blocks']:
            if b['instructions'][0]['opcode'] not in self.handlers:
                raise programerror('unrecognized decoded handler')
        return program

    def decode(self):
        roots, errors = probecontainers(self.tree)
        if errors or len(roots) != 1:
            raise programerror('large root container unresolved')
        root = roots[0]
        nodes = [self.blocks(root)]
        queue = deque([0])
        identities = {}
        links = []
        root['node_id'] = 0
        while queue:
            parentid = queue.popleft()
            parent = nodes[parentid]
            sections = recoverchildsections(self.tree, parent, codecs=self.codecs, blobs=self.blobs)
            parent['unresolved_child_indices'] = sorted(set(range(len(parent['prototype']['children']))) - set(sections))
            parent['child_node_ids'] = {}
            for index, child in sorted(sections.items()):
                identity = (hashlib.sha256(child['payload']).hexdigest(), tuple(child['header']))
                if identity not in identities:
                    if len(nodes) >= 10000:
                        raise programerror('nested prototype graph budget exceeded')
                    child['prototype'] = parseprototype(child['section_bytes'], adaptervariant=True)
                    child['node_id'] = len(nodes)
                    identities[identity] = len(nodes)
                    self.blocks(child)
                    nodes.append(child)
                    queue.append(child['node_id'])
                nodeid = identities[identity]
                parent['child_node_ids'][index] = nodeid
                links.append({'parent': parentid, 'index': index, 'child': nodeid, 'captures': child['capture_pairs']})
        return {'root': 0, 'nodes': nodes, 'child_links': links, 'source_recovered': False, 'complete_source_backend': False}

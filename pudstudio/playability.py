from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from .game_assets import GameTileset
from .map_tools import TOWN_HALL_TYPES, GOLD_MINE_TYPE, OIL_PATCH_TYPE

@dataclass(frozen=True)
class StartPlayability:
    free_tiles: int
    building_sites: int
    reachable_mines: int
    mine_walk: int
    reachable_trees: int
    exit_tiles: int
    connected_players: int
    reachable_expansions: int = 0
    lumber_walk: int = -1

def audit_playability(width, height, terrain, starts, units, player_mines, footprint, radius=16):
    """Audit the final MTXM and immobile objects, not the generator's raw paint."""
    n=width*height
    # Cache by tile id; tree transitions are not passable.
    movement={t:GameTileset.movement_values_for_tile(t) for t in set(terrain)}
    ground={i for i,t in enumerate(terrain) if movement[t][0]==1}
    forest={i for i,t in enumerate(terrain) if movement[t][1]==0xFFFE}
    # Include every actual building, resource and solid neutral landmark.
    # Start markers and mobile troops are not permanent obstacles.
    def rect(unit):
        w,h=footprint(unit.type_id)
        return {y*width+x for y in range(max(0,unit.y),min(height,unit.y+max(1,h)))
                for x in range(max(0,unit.x),min(width,unit.x+max(1,w)))}
    def neighbors(i):
        x,y=i%width,i//width
        if x: yield i-1
        if x+1<width: yield i+1
        if y: yield i-width
        if y+1<height: yield i+width
    blocked=set()
    halls={}
    for u in units:
        if 0x3A<=u.type_id<=0x63 and u.type_id not in (0x5E,0x5F) or u.type_id in (0x64,0x65,0x66,0x67,0x68):
            blocked.update(rect(u))
        if u.type_id in TOWN_HALL_TYPES:
            halls.setdefault(u.owner,u)
    walkable=ground-blocked
    def edge(cells):
        return {j for i in cells for j in neighbors(i) if j not in cells}
    roots=[]
    for player,(x,y) in enumerate(starts):
        hall=halls.get(player)
        roots.append((edge(rect(hall)) if hall else {y*width+x}) & walkable)
    assigned={(m.x,m.y,m.type_id) for mines in player_mines for m in mines}
    expansions=[u for u in units if u.type_id==GOLD_MINE_TYPE and (u.x,u.y,u.type_id) not in assigned]
    expansion_edges=[edge(rect(u)) for u in expansions]
    rows=[]
    for player,(sx,sy) in enumerate(starts):
        dist={i:0 for i in roots[player]}
        q=deque(dist)
        while q:
            i=q.popleft()
            for j in neighbors(i):
                if j in walkable and j not in dist:
                    dist[j]=dist[i]+1;q.append(j)
        nearby={i for i in dist if abs(i%width-sx)<=radius and abs(i//width-sy)<=radius and dist[i]<=radius*2}
        # Greedily count disjoint 3x3 footprints with a clear approach.
        sites=0
        available=set(nearby)
        for y in range(max(0,sy-radius),min(height-2,sy+radius-1)):
            for x in range(max(0,sx-radius),min(width-2,sx+radius-1)):
                cells={ (y+dy)*width+x+dx for dy in range(3) for dx in range(3)}
                if cells<=available and len(edge(cells)&nearby)>=3:
                    sites+=1;available.difference_update(cells)
        distances=[]
        for mine in player_mines[player]:
            access=edge(rect(mine)) & dist.keys()
            if access:distances.append(min(dist[i] for i in access))
        # Count the actual forest mass reachable from its exposed chopping edge.
        trees={i for i in forest if abs(i%width-sx)<=radius+4 and abs(i//width-sy)<=radius+4}
        exposed={i for i in trees if any(j in dist and dist[j]<=radius*2+8 for j in neighbors(i))}
        lumber_walk=min((dist[j] for i in exposed for j in neighbors(i) if j in dist),default=-1)
        tq=deque(exposed)
        while tq:
            i=tq.popleft()
            for j in neighbors(i):
                if j in trees and j not in exposed:
                    exposed.add(j);tq.append(j)
        connected=sum(bool(r & dist.keys()) for r in roots)
        rows.append(StartPlayability(len(nearby),sites,len(distances),min(distances,default=-1),len(exposed),len(roots[player]),connected,sum(bool(e & dist.keys()) for e in expansion_edges),lumber_walk))
    return tuple(rows)

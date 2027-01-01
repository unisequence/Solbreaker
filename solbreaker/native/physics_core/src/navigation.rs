//! Budgeted eight-way A* over the same directed cells as the clearance raster.
//! Own only the frontier and visited nodes. Borrow live edge masks for one
//! slice of work so destruction can open ground while a search is pending.
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::{ptr, slice};

const PENDING: i32 = -1;
const EXHAUSTED: i32 = -2;
const INVALID: i32 = -3;
const DIAGONAL: f64 = std::f64::consts::SQRT_2;
const DIRECTIONS: [(i32, i32); 8] = [
    (1, 0),
    (0, 1),
    (-1, 0),
    (0, -1),
    (1, 1),
    (-1, 1),
    (-1, -1),
    (1, -1),
];

#[derive(Debug, Copy, Clone, PartialEq)]
struct Entry {
    score: f64,
    cost: f64,
    node: u32,
}

impl Eq for Entry {}
impl PartialOrd for Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
impl Ord for Entry {
    fn cmp(&self, other: &Self) -> Ordering {
        // Match heapq's (g + h, g, cell) tuple including both tie breaks.
        other
            .score
            .total_cmp(&self.score)
            .then_with(|| other.cost.total_cmp(&self.cost))
            .then_with(|| other.node.cmp(&self.node))
    }
}

struct Grid<'a> {
    edges: &'a [u8],
    climb: Option<&'a [u8]>,
    costs: Option<&'a [u8]>,
    landmarks: [Option<&'a [u32]>; 4],
}

pub struct Search {
    width: u32,
    cells: usize,
    goal: u32,
    limit: usize,
    blocked: HashSet<u32>,
    tail: HashSet<u32>,
    frontier: BinaryHeap<Entry>,
    visited: HashMap<u32, (f64, u32)>,
}

impl Search {
    fn estimate(&self, node: u32, grid: &Grid) -> f64 {
        let w = self.width;
        let dx = (node % w).abs_diff(self.goal % w);
        let dz = (node / w).abs_diff(self.goal / w);
        let mut h = dx.max(dz) as f64 + (DIAGONAL - 1.) * dx.min(dz) as f64;
        for (i, field) in grid.landmarks.iter().enumerate() {
            let Some(values) = field else { break };
            let a = values[node as usize];
            let b = values[self.goal as usize];
            if a != u32::MAX && b != u32::MAX {
                let delta = if i % 2 == 0 {
                    b as f64 - a as f64
                } else {
                    a as f64 - b as f64
                };
                h = h.max(delta / 256.);
            }
        }
        h
    }

    fn advance(&mut self, grid: Grid, budget: u32, used: &mut u32) -> i32 {
        while *used < budget {
            let Some(Entry { node, cost, .. }) = self.frontier.pop() else {
                return EXHAUSTED;
            };
            *used += 1; // Stale pops also consume the shared arena budget.
            if self.visited[&node].0 != cost {
                continue;
            }
            if node == self.goal || self.tail.contains(&node) {
                return node as i32;
            }
            let at = node as usize;
            let mut mask = grid.edges[at] & grid.climb.map_or(u8::MAX, |m| m[at]);
            while mask != 0 {
                let bit = mask.trailing_zeros() as usize;
                mask &= mask - 1;
                let (dx, dz) = DIRECTIONS[bit];
                let row = dz * self.width as i32;
                let next = (node as i32 + dx + row) as u32;
                if next as usize >= self.cells {
                    return INVALID;
                }
                if !self.blocked.is_empty()
                    && (self.blocked.contains(&next)
                        || (dx != 0
                            && dz != 0
                            && (self.blocked.contains(&((node as i32 + dx) as u32))
                                || self.blocked.contains(&((node as i32 + row) as u32)))))
                {
                    continue;
                }
                let distance = if bit < 4 { 1. } else { DIAGONAL };
                let weight = grid
                    .costs
                    .map_or(1., |table| table[at * 8 + bit] as f64 / 16.);
                let g = cost + distance * weight;
                match self.visited.get(&next) {
                    Some(&(old, _)) if g >= old => continue,
                    None if self.visited.len() >= self.limit => continue,
                    _ => {}
                }
                self.visited.insert(next, (g, node));
                self.frontier.push(Entry {
                    score: g + self.estimate(next, &grid),
                    cost: g,
                    node: next,
                });
            }
        }
        PENDING
    }
}

/// # Safety
/// Both input arrays must contain their stated numbers of cell IDs.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_route_create(
    width: u32,
    cells: u32,
    start: u32,
    goal: u32,
    limit: u32,
    blocked: *const u32,
    n_blocked: u32,
    tail: *const u32,
    n_tail: u32,
) -> *mut Search {
    if width == 0
        || cells > 262144
        || cells % width != 0
        || start >= cells
        || goal >= cells
        || limit == 0
        || n_blocked > 32
        || n_tail > 16384
        || (n_blocked != 0 && blocked.is_null())
        || (n_tail != 0 && tail.is_null())
    {
        return ptr::null_mut();
    }
    catch_unwind(|| {
        let ids = |p, n| {
            if n == 0 {
                HashSet::new()
            } else {
                slice::from_raw_parts(p, n as usize)
                    .iter()
                    .copied()
                    .collect()
            }
        };
        Box::into_raw(Box::new(Search {
            width,
            cells: cells as usize,
            goal,
            limit: limit as usize,
            blocked: ids(blocked, n_blocked),
            tail: ids(tail, n_tail),
            frontier: BinaryHeap::from([Entry {
                score: 0.,
                cost: 0.,
                node: start,
            }]),
            visited: HashMap::from([(start, (0., start))]),
        }))
    })
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// Search is exclusively borrowed for this call. Edges and optional climb
/// flags have one byte per cell, costs eight. Each present landmark field
/// holds one u32 per cell. All buffers stay with the caller.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_route_advance(
    handle: *mut Search,
    budget: u32,
    used: *mut u32,
    edges: *const u8,
    climb: *const u8,
    costs: *const u8,
    fields: *const [*const u32; 4],
) -> i32 {
    if handle.is_null() || used.is_null() || edges.is_null() || fields.is_null() {
        return INVALID;
    }
    catch_unwind(AssertUnwindSafe(|| {
        let search = &mut *handle;
        let n = search.cells;
        let grid = Grid {
            edges: slice::from_raw_parts(edges, n),
            climb: (!climb.is_null()).then(|| slice::from_raw_parts(climb, n)),
            costs: (!costs.is_null()).then(|| slice::from_raw_parts(costs, n * 8)),
            landmarks: (*fields).map(|p| (!p.is_null()).then(|| slice::from_raw_parts(p, n))),
        };
        *used = 0;
        search.advance(grid, budget, &mut *used)
    }))
    .unwrap_or(INVALID)
}

/// # Safety
/// The search must be live and must not be modified during this call.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_route_parent(handle: *const Search, node: u32) -> i32 {
    handle
        .as_ref()
        .and_then(|s| s.visited.get(&node))
        .map_or(INVALID, |&(_, p)| p as i32)
}

/// # Safety
/// Release a handle returned by solbreaker_route_create exactly once.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_route_destroy(handle: *mut Search) {
    if !handle.is_null() {
        drop(Box::from_raw(handle));
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn budgets_and_uphill_costs_survive_between_calls() {
        // Three cells along each row. The lower detour is longer but cheap.
        let edges = [3, 5, 6, 9, 5, 12];
        let mut costs = [16; 48];
        costs[0] = 255;
        let mut used = 0;
        unsafe {
            let handle = solbreaker_route_create(3, 6, 0, 2, 10, ptr::null(), 0, ptr::null(), 0);
            let mut advance = |cap| {
                solbreaker_route_advance(
                    handle,
                    cap,
                    &mut used,
                    edges.as_ptr(),
                    ptr::null(),
                    costs.as_ptr(),
                    &[ptr::null(); 4],
                )
            };
            assert_eq!(advance(1), PENDING);
            assert_eq!(advance(3), PENDING);
            assert_eq!(advance(1), 2);
            assert_eq!(used, 1);
            assert_eq!(solbreaker_route_parent(handle, 2), 5);
            assert_eq!(solbreaker_route_parent(handle, 4), 3);
            solbreaker_route_destroy(handle);
        }
    }

    #[test]
    fn learned_corner_and_one_way_mask_block_diagonal() {
        // Temporary exclusion on the horizontal neighbour and no vertical exit.
        let mut used = 0;
        unsafe {
            let handle = solbreaker_route_create(2, 4, 0, 3, 4, [1].as_ptr(), 1, ptr::null(), 0);
            let status = solbreaker_route_advance(
                handle,
                4,
                &mut used,
                [19, 6, 9, 12].as_ptr(),
                [17, 255, 255, 255].as_ptr(),
                ptr::null(),
                &[ptr::null(); 4],
            );
            assert_eq!(status, EXHAUSTED);
            assert_eq!(used, 1);
            solbreaker_route_destroy(handle);
        }
    }
}

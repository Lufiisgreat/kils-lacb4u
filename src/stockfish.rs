use anyhow::{anyhow, ensure, Context, Result};
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

pub const MATE_SCORE: i32 = 10_000;

pub struct Stockfish {
    path: String,
    process: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

pub struct SearchLine {
    pub score: i32,
    pub moves: Vec<String>,
}

#[derive(Clone, Copy)]
pub enum PositionScore {
    Centipawns(i32),
    Mate(i32),
}

pub struct BestMove {
    pub notation: String,
    pub mate: Option<u32>,
    pub reply: Option<String>,
    pub score: Option<PositionScore>,
    pub pv: Vec<String>,
}

impl Stockfish {
    /// Creates a new instance of Stockfish and starts the engine process.
    pub fn new(path: &str) -> Result<Self> {
        Self::spawn(path, Command::new(path))
    }

    pub fn new_background(path: &str) -> Result<Self> {
        let mut command = Command::new("nice");
        command.args(["-n", "5", "--", path]);
        Self::spawn(path, command).or_else(|_| Self::new(path))
    }

    fn spawn(path: &str, mut command: Command) -> Result<Self> {
        let mut process = command.stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .context("Failed to start Stockfish process")?;

        let stdin = process.stdin.take().context("Failed to open stdin")?;
        let stdout = BufReader::new(process.stdout.take().context("Failed to open stdout")?);

        Ok(Self {
            path: path.to_string(),
            process,
            stdin,
            stdout,
        })
    }

    /// Sends a command to Stockfish.
    fn send_command(&mut self, command: &str) -> Result<()> {
        writeln!(self.stdin, "{}", command).context("Failed to write command to Stockfish")?;
        self.stdin.flush().context("Failed to flush stdin")?;
        Ok(())
    }

    /// Reads the next line from Stockfish output.
    fn read_line(&mut self) -> Result<String> {
        let mut line = String::new();
        let bytes = self
            .stdout
            .read_line(&mut line)
            .context("Failed to read line from Stockfish")?;
        if bytes == 0 {
            return Err(anyhow!("Stockfish closed its output"));
        }
        Ok(line.trim().to_string())
    }

    pub fn path(&self) -> &str {
        &self.path
    }

    pub fn legal_moves(&mut self, fen: &str) -> Result<Vec<String>> {
        self.send_command(&format!("position fen {fen}"))?;
        self.send_command("go perft 1")?;
        let mut moves = Vec::new();
        loop {
            let line = self.read_line()?;
            if let Some(count) = line.strip_prefix("Nodes searched:") {
                let count: usize = count.trim().parse().context("Invalid legal move count")?;
                ensure!(moves.len() == count, "Incomplete Stockfish legal move list");
                return Ok(moves);
            }
            if let Some((move_, nodes)) = line.split_once(':') {
                if nodes.trim() == "1" && is_uci_move(move_) {
                    moves.push(move_.to_owned());
                }
            }
        }
    }

    pub fn review_search(
        &mut self,
        fen: &str,
        depth: u32,
        candidates: usize,
        only_move: Option<&str>,
        time_ms: u32,
    ) -> Result<(u32, Vec<SearchLine>)> {
        self.send_command(&format!("setoption name MultiPV value {candidates}"))?;
        self.send_command(&format!("position fen {fen}"))?;
        let mut command = format!("go depth {depth} movetime {time_ms}");
        if let Some(move_) = only_move {
            command.push_str(&format!(" searchmoves {move_}"));
        }
        self.send_command(&command)?;

        let mut iterations: BTreeMap<u32, BTreeMap<usize, SearchLine>> = BTreeMap::new();
        loop {
            let line = self.read_line()?;
            if line.starts_with("bestmove ") {
                break;
            }
            let tokens: Vec<_> = line.split_whitespace().collect();
            if tokens.first() != Some(&"info")
                || tokens
                    .iter()
                    .any(|word| matches!(*word, "lowerbound" | "upperbound"))
            {
                continue;
            }
            let after = |key| tokens.iter().position(|token| *token == key).map(|i| i + 1);
            let (Some(depth_at), Some(rank_at), Some(score_at), Some(pv_at)) = (
                after("depth"),
                after("multipv"),
                after("score"),
                after("pv"),
            ) else {
                continue;
            };
            let (Some(depth), Some(rank), Some(value)) = (
                tokens
                    .get(depth_at)
                    .and_then(|token| token.parse::<u32>().ok()),
                tokens
                    .get(rank_at)
                    .and_then(|token| token.parse::<usize>().ok()),
                tokens
                    .get(score_at + 1)
                    .and_then(|token| token.parse::<i32>().ok()),
            ) else {
                continue;
            };
            let score = match tokens.get(score_at).copied() {
                Some("cp") => value.clamp(1 - MATE_SCORE, MATE_SCORE - 1),
                Some("mate") if value != 0 => value.signum() * MATE_SCORE,
                _ => continue,
            };
            if pv_at < tokens.len() {
                iterations.entry(depth).or_default().insert(
                    rank,
                    SearchLine {
                        score,
                        moves: tokens[pv_at..]
                            .iter()
                            .map(|token| token.to_string())
                            .collect(),
                    },
                );
            }
        }
        self.send_command("setoption name MultiPV value 1")?;
        // Prefer a complete iteration so both alternatives were searched equally deeply.
        let complete_depth = iterations
            .iter()
            .rev()
            .find(|(_, lines)| (1..=candidates).all(|rank| lines.contains_key(&rank)))
            .map(|(depth, _)| *depth);
        let selected_depth = complete_depth
            .or_else(|| iterations.keys().next_back().copied())
            .context("Stockfish produced no review score")?;
        let lines = iterations.remove(&selected_depth).unwrap();
        Ok((selected_depth, lines.into_values().collect()))
    }

    /// Gets the best move for a given FEN and depth.
    pub fn get_best_move(
        &mut self,
        fen: &str,
        depth: u32,
        move_time_ms: Option<u32>,
    ) -> Result<BestMove> {
        self.send_command(&format!("position fen {}", fen))?;
        let mut search = format!("go depth {depth}");
        if let Some(ms) = move_time_ms {
            search.push_str(&format!(" movetime {ms}"));
        }
        self.send_command(&search)?;

        let mut reached_depth = None;
        let mut scored_line = None;
        loop {
            let line = self.read_line()?;
            if let Some(info) = line.strip_prefix("info depth ") {
                // Skip transient bounds and associate the score with its first move.
                if let Some((summary, pv)) = info.split_once(" pv ") {
                    if !summary.contains("bound") {
                        scored_line = summary.split_once(" score ").and_then(|(_, score)| {
                            let mut fields = score.split_whitespace();
                            let kind = fields.next()?;
                            let value = fields.next()?.parse::<i32>().ok()?;
                            let score = match kind {
                                "cp" => PositionScore::Centipawns(value),
                                "mate" if value != 0 => PositionScore::Mate(value),
                                _ => return None,
                            };
                            let moves: Vec<_> = pv.split_whitespace().take_while(|mv| is_uci_move(mv))
                                .take(7).map(str::to_owned).collect();
                            (!moves.is_empty()).then_some((moves, score))
                        });
                    }
                }
                if let Some(depth) = info
                    .split_whitespace()
                    .next()
                    .and_then(|word| word.parse::<u32>().ok())
                {
                    reached_depth = Some(reached_depth.unwrap_or(0).max(depth));
                }
            }
            if let Some(best) = line.strip_prefix("bestmove ") {
                if let Some(depth) = reached_depth {
                    println!("Stockfish reached depth {depth}");
                }
                let mut words = best.split_whitespace();
                let notation = words
                    .next()
                    .filter(|move_| is_uci_move(move_))
                    .context("Stockfish returned no legal move")?;
                let reply = if words.next() == Some("ponder") {
                    words.next().filter(|move_| is_uci_move(move_)).map(str::to_owned)
                } else {
                    None
                };
                let (pv, score) = scored_line
                    .filter(|(moves, _)| moves.first().is_some_and(|first| first == notation))
                    .map_or((Vec::new(), None), |(moves, value)| (moves, Some(value)));
                let mate = match score {
                    Some(PositionScore::Mate(distance)) if distance > 0 => Some(distance as u32),
                    _ => None,
                };
                return Ok(BestMove { notation: notation.to_owned(), mate, reply, score, pv });
            }
        }
    }

    /// Makes a move from a given FEN and retrieves the new FEN.
    pub fn make_move_and_get_fen(&mut self, fen: &str, move_: &str) -> Result<String> {
        self.send_command(&format!("position fen {} moves {}", fen, move_))?;
        self.send_command("d")?;

        loop {
            let line = self.read_line()?;
            if let Some(fen) = line.strip_prefix("Fen: ") {
                ensure!(
                    fen.split_whitespace().count() == 6,
                    "Incomplete Stockfish FEN"
                );
                return Ok(fen.to_owned());
            }
        }
    }
}

fn is_uci_move(move_: &str) -> bool {
    matches!(
        move_.as_bytes(),
        [b'a'..=b'h', b'1'..=b'8', b'a'..=b'h', b'1'..=b'8']
            | [
                b'a'..=b'h',
                b'1'..=b'8',
                b'a'..=b'h',
                b'1'..=b'8',
                b'q' | b'r' | b'b' | b'n'
            ]
    )
}

impl Drop for Stockfish {
    fn drop(&mut self) {
        let _ = self.process.kill();
        let _ = self.process.wait();
    }
}

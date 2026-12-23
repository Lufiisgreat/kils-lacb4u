use crate::{
    arg_parser::Args,
    board_rules::{self, legal_replies, matching_reply, placement},
    chess_detection::{get_best_chessboard_match, ChessDetection, DetectionLevel},
    input_capture::InputCaptureTrait,
    move_review::{self, MoveReview},
    promotion::{piece_name, Picker},
    stockfish::Stockfish,
};
use anyhow::{Context, Result};
use imageproc::image::{DynamicImage, ImageFormat};
use ndarray::{ArrayBase, IxDyn, OwnedRepr};
use std::ffi::OsStr;
use std::io::{Cursor, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc::SyncSender;
use std::time::{Duration, Instant};

const STARTING_BOARD: &str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR";
const STARTING_FEN: &str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

type Detections = ArrayBase<OwnedRepr<f32>, IxDyn>;

struct BoardFrame {
    image: DynamicImage,
    board: String,
    detection: Detections,
}

struct SentMove {
    before: String,
    notation: String,
    retried: bool,
}

struct OpponentTurn {
    after_our_move: String,
    replies: Vec<(String, String)>,
    sent: Option<SentMove>,
}

impl OpponentTurn {
    fn new(after_our_move: String, sent: Option<SentMove>) -> Result<Self> {
        let replies = legal_replies(&after_our_move)?;
        Ok(Self {
            after_our_move,
            replies,
            sent,
        })
    }
}

enum NextTurn {
    Visible(BoardFrame),
    Reply(BoardFrame, String, String),
    Resync(BoardFrame, String),
    Retry(BoardFrame),
}

pub fn play(
    screenshot_delay: f32,
    stockfish_depth: u32,
    stockfish_move_time_ms: Option<u32>,
    mut stockfish: Stockfish,
    recheck_after_change: bool,
    play_initial_position: bool,
    move_delay: f32,
    args: &Args,
    chess_detector: &mut ChessDetection,
    mut input_capture: Box<dyn InputCaptureTrait>,
) -> Result<()> {
    let detection_level = if args.refined_search {
        DetectionLevel::Refined
    } else {
        DetectionLevel::Basic
    };
    let is_white_pov = args.pov == crate::arg_parser::Pov::W;
    let prefer_brilliant = std::env::var("CHUST_BRILLIANT").as_deref() == Ok("1");
    let mut candidate_engine = match Stockfish::new(stockfish.path()) {
        Ok(engine) => Some(engine),
        Err(error) => {
            eprintln!("Candidate analysis unavailable: {error:#}");
            None
        }
    };
    let (candidate_limit, candidate_time) = if prefer_brilliant {
        (5, 450)
    } else {
        (2, stockfish_move_time_ms.unwrap_or(450).min(450))
    };
    let guide = std::env::var("CHUST_MODE").as_deref() == Ok("guide");
    // Guide only observes moves. A unique legal transition needs no extra
    // capture before searching, while Auto still confirms before clicking.
    let recheck_after_change = recheck_after_change && !guide;
    let screenshot_delay = if guide { screenshot_delay.min(0.06) } else { screenshot_delay };
    let reviewer = move_review::start(stockfish.path().to_owned());
    let mut move_id = 0;
    let review_depth = stockfish_depth.saturating_add(5).clamp(11, 14);
    let player = if is_white_pov { "w" } else { "b" };
    let castling = match (args.castle_w, args.castle_b) {
        (true, true) => "KQkq",
        (true, false) => "KQ",
        (false, true) => "kq",
        (false, false) => "-",
    };
    let turn_detector = std::env::var_os("CHUST_TURN_DETECTOR");
    let mut tracking = None;
    let mut saw_skin_color_mismatch = false;
    let screenshot_delay = Duration::from_secs_f32(screenshot_delay);

    println!("Waiting for a stable board position...");
    let mut frame = wait_for_stable_position(
        &detection_level,
        is_white_pov,
        &mut input_capture,
        chess_detector,
        screenshot_delay,
    )?;
    let play_initial_position = if let Some(detector) = turn_detector.as_deref() {
        loop {
            match read_turn(detector, &frame.image) {
                Some(true) => break true,
                Some(false) => break false,
                None => {
                    println!("Waiting for a readable turn indicator; checking the board again.");
                    frame = wait_for_stable_position(
                        &detection_level,
                        is_white_pov,
                        &mut input_capture,
                        chess_detector,
                        screenshot_delay,
                    )?;
                }
            }
        }
    } else {
        play_initial_position
    };

    let is_opening = frame.board.eq_ignore_ascii_case(STARTING_BOARD);
    if is_opening {
        frame.board = STARTING_BOARD.to_owned();
    }
    println!("Position: {}", frame.board);
    let mut current_board = frame.board.clone();
    let mut pending = if play_initial_position && (is_white_pov || !is_opening) {
        println!("It is your turn. Playing the current position...");
        Some(NextTurn::Visible(frame))
    } else {
        if !is_white_pov && is_opening {
            tracking = Some(OpponentTurn::new(STARTING_FEN.to_owned(), None)?);
        }
        println!("Board detected. Waiting for a move...");
        None
    };

    loop {
        let wait_started = Instant::now();
        let next = if let Some(turn) = pending.take() {
            turn
        } else {
            wait_for_turn(
                &current_board,
                &detection_level,
                is_white_pov,
                &mut input_capture,
                chess_detector,
                screenshot_delay,
                recheck_after_change,
                tracking.as_ref(),
                turn_detector.as_deref(),
                player,
            )?
        };
        let mut last_capture = None;
        let (frame, mut position) = match next {
            NextTurn::Visible(frame) => (frame, None),
            NextTurn::Reply(frame, played, after) => {
                let previous = tracking
                    .take()
                    .context("Missing tracked opponent position")?;
                if !saw_skin_color_mismatch && placement(&after) != frame.board {
                    println!(
                        "Tracking piece sides from legal moves; skin colors differ from detection."
                    );
                    saw_skin_color_mismatch = true;
                }
                move_id += 1;
                println!(
                    "Opponent move: {move_id} {} -> {}",
                    &played[..2],
                    &played[2..]
                );
                last_capture = capture_landing_square(&previous.after_our_move, &played);
                queue_review(
                    &reviewer,
                    move_id,
                    previous.after_our_move,
                    played,
                    review_depth,
                );
                (frame, Some(after))
            }
            NextTurn::Resync(frame, fen) => {
                println!("Board resynced in place. Your turn confirmed.");
                (frame, Some(fen))
            }
            NextTurn::Retry(frame) => {
                let sent = tracking
                    .as_mut()
                    .and_then(|turn| turn.sent.as_mut())
                    .context("Missing move to retry")?;
                sent.retried = true;
                println!("Move was not accepted. Retrying {} once.", sent.notation);
                if let Err(error) = send_move(
                    &frame.detection,
                    &sent.notation,
                    is_white_pov,
                    move_delay,
                    &mut input_capture,
                ) {
                    println!("Move click failed: {error:#}");
                }
                continue;
            }
        };
        let board = frame.board.as_str();
        if position.is_none() && !is_white_pov && board != STARTING_BOARD {
            let replies = legal_replies(STARTING_FEN)?;
            if let Some((played, after)) = matching_reply(&replies, board) {
                move_id += 1;
                println!(
                    "Opponent move: {move_id} {} -> {}",
                    &played[..2],
                    &played[2..]
                );
                queue_review(
                    &reviewer,
                    move_id,
                    STARTING_FEN.to_owned(),
                    played.clone(),
                    review_depth,
                );
                position = Some(after.clone());
            }
        }
        anyhow::ensure!(
            position.is_some() || (board.contains('K') && board.contains('k')),
            "Could not establish piece sides. Start Chust from the opening position for custom skins."
        );
        let fen = position.unwrap_or_else(|| {
            let rights = if board == STARTING_BOARD {
                "KQkq"
            } else {
                castling
            };
            format!("{board} {player} {rights} - 0 1")
        });
        // Keep the tracked rights for review and apply the user's castling flags to play.
        let mut fields: Vec<_> = fen.split_whitespace().collect();
        let play_rights: String = fields[2]
            .chars()
            .filter(|right| castling.contains(*right))
            .collect();
        fields[2] = if play_rights.is_empty() {
            "-"
        } else {
            play_rights.as_str()
        };

        let engine_fen = fields.join(" ");
        if let Err(error) = board_rules::parse(&engine_fen) {
            println!("Waiting for a valid board ({error}); recapturing.");
            tracking = None;
            current_board = board.to_owned();
            continue;
        }
        println!("Position: {}", placement(&fen));
        let search_started = Instant::now();
        // Each engine owns its UCI stream and hash table. Compare only
        // results from this position, after the full main search completes.
        let (primary, candidates) = std::thread::scope(|scope| {
            let worker = candidate_engine.as_mut().map(|engine| {
                scope.spawn(|| {
                    move_review::candidate_lines(
                        engine, &engine_fen, stockfish_depth, candidate_limit, candidate_time,
                    )
                })
            });
            let primary = stockfish.get_best_move(&engine_fen, stockfish_depth, stockfish_move_time_ms);
            let candidates = worker.map(|task| {
                task.join().unwrap_or_else(|_| Err(anyhow::anyhow!("Candidate worker stopped")))
            });
            (primary, candidates)
        });
        let crate::stockfish::BestMove { notation: best_move, mate, reply } = primary?;
        let candidates = candidates
            .and_then(|result| match result {
                Ok(lines) => Some(lines),
                Err(error) => {
                    eprintln!("Candidate analysis skipped: {error:#}");
                    None
                }
            })
            .unwrap_or_default();
        let alternative = if prefer_brilliant && mate.is_none() {
            move_review::brilliant_choice(&engine_fen, &best_move, &candidates)
                .unwrap_or_else(|error| {
                    eprintln!("Brilliant search skipped: {error:#}");
                    None
                })
        } else {
            None
        };
        let brilliant = alternative.is_some();
        let best_move = alternative.unwrap_or(best_move);
        let evidence = CommentEvidence {
            mate,
            reply: reply.as_deref(),
            last_capture,
            only_hold: move_review::only_move_that_holds(&candidates, &best_move),
        };
        let after = board_rules::apply_move(&fen, &best_move)?;
        println!(
            "Move timing: board/turn wait {} ms, Stockfish {} ms.",
            search_started.duration_since(wait_started).as_millis(),
            search_started.elapsed().as_millis()
        );
        move_id += 1;
        let review_played = |played: String| {
            if brilliant && played == best_move {
                println!("Move rating: {move_id} Brilliant");
            } else {
                queue_review(&reviewer, move_id, fen.clone(), played, review_depth);
            }
        };
        let comment = if brilliant {
            "BRILLIANT MOVE".to_owned()
        } else {
            move_comment(&fen, &after, &best_move, evidence).unwrap_or_default()
        };
        if guide {
            println!("Guide comment: {comment}");
            let (played, result, reply) = wait_for_manual_move(
                &frame, &fen, &best_move, is_white_pov, &mut input_capture,
                chess_detector, &detection_level, screenshot_delay,
            )?;
            println!("Playing move: {move_id} {} -> {}", &played[..2], &played[2..]);
            current_board = placement(&result).to_owned();
            println!("Position: {current_board} {played}");
            review_played(played);
            tracking = Some(OpponentTurn::new(result, None)?);
            pending = reply;
            continue;
        }
        if best_move.len() == 5 {
            let (played, promoted_board) = complete_promotion(
                &frame,
                &fen,
                &best_move,
                is_white_pov,
                move_delay,
                chess_detector,
                &mut input_capture,
                turn_detector.as_deref(),
            )?;
            println!(
                "Playing move: {move_id} {} -> {}",
                &played[..2],
                &played[2..]
            );
            let actual_comment = if played == best_move {
                comment
            } else {
                move_comment(
                    &fen, &promoted_board, &played,
                    CommentEvidence { last_capture, ..CommentEvidence::default() },
                ).unwrap_or_default()
            };
            println!("Move comment: {move_id} {actual_comment}");
            current_board = placement(&promoted_board).to_owned();
            println!("Position: {current_board} {played}");
            review_played(played);
            tracking = Some(OpponentTurn::new(promoted_board, None)?);
            continue;
        }
        println!(
            "Playing move: {move_id} {} -> {}",
            &best_move[0..2],
            &best_move[2..]
        );
        println!("Move comment: {move_id} {comment}");

        if let Err(error) = send_move(
            &frame.detection,
            &best_move,
            is_white_pov,
            move_delay,
            &mut input_capture,
        ) {
            println!("Move click failed: {error:#}");
        }
        review_played(best_move.clone());

        current_board = placement(&after).to_owned();
        println!("Expected position: {current_board} {best_move}");
        tracking = Some(OpponentTurn::new(
            after,
            Some(SentMove {
                before: fen,
                notation: best_move,
                retried: false,
            }),
        )?);
    }
}

fn complete_promotion(
    before: &BoardFrame,
    fen: &str,
    notation: &str,
    is_white_pov: bool,
    move_delay: f32,
    chess_detector: &mut ChessDetection,
    input_capture: &mut Box<dyn InputCaptureTrait>,
    turn_detector: Option<&OsStr>,
) -> Result<(String, String)> {
    let role = char::from(notation.as_bytes()[4]);
    let (geometry, _) =
        get_best_chessboard_match(&before.detection).context("Board not found before promotion")?;
    let picker = Picker::new(geometry, &notation[2..4], is_white_pov)
        .context("Invalid promotion square or board size")?;
    let had_picker = picker.is_visible(&before.image);

    let mut outcomes = Vec::new();
    for alternative in ['q', 'r', 'b', 'n'] {
        let played = format!("{}{alternative}", &notation[..4]);
        let after = board_rules::apply_move(fen, &played)?;
        let replies = legal_replies(&after)?;
        outcomes.push((played, after, replies));
    }

    println!("Promoting pawn to {}.", piece_name(role));
    if let Err(error) = send_move(
        &before.detection,
        notation,
        is_white_pov,
        move_delay,
        input_capture,
    ) {
        println!("Move click failed: {error:#}");
    }
    let started = Instant::now();
    let mut last_board = started;
    let mut seen_picker = false;
    let mut clicked = None;
    let mut clicks = 0;
    let mut retried_pawn = false;
    let mut waiting_notice = false;
    loop {
        std::thread::sleep(Duration::from_millis(120));
        let image = match input_capture.screenshot() {
            Ok(image) => image,
            Err(error) => {
                anyhow::ensure!(
                    last_board.elapsed() < Duration::from_secs(10),
                    "Lost board during promotion: {error}"
                );
                continue;
            }
        };
        let visible = !had_picker
            && image.width() == before.image.width()
            && image.height() == before.image.height()
            && picker.is_visible(&image);
        if visible {
            last_board = Instant::now();
            if seen_picker
                && clicks < 2
                && clicked.is_none_or(|time: Instant| time.elapsed() >= Duration::from_millis(650))
            {
                let (x, y) = picker.option(role).context("Unknown promotion piece")?;
                println!("Selecting {} from the promotion picker.", piece_name(role));
                clicks += 1;
                clicked = Some(Instant::now());
                if let Err(error) = input_capture.click_at(x, y) {
                    println!("Promotion click failed: {error:#}");
                }
            }
        } else {
            let reading = read_board(&image, chess_detector, is_white_pov, &DetectionLevel::Basic)
                .or_else(|_| {
                    read_board(
                        &image,
                        chess_detector,
                        is_white_pov,
                        &DetectionLevel::Refined,
                    )
                });
            if let Ok((board, detection)) = reading {
                last_board = Instant::now();
                let mut matched = outcomes.iter().filter(|(_, after, replies)| {
                    placement(after).eq_ignore_ascii_case(&board)
                        || matching_reply(replies, &board).is_some()
                });
                if let Some(first) = matched.next() {
                    let confirmed = if let Some(second) = matched.next() {
                        // An immediate capture can erase evidence of the chosen piece.
                        clicked.and_then(|_| {
                            [first, second]
                                .into_iter()
                                .chain(matched)
                                .find(|(played, _, _)| played == notation)
                        })
                    } else {
                        Some(first)
                    };
                    if let Some((played, after, _)) = confirmed {
                        println!(
                            "Promotion confirmed: {}.",
                            piece_name(char::from(played.as_bytes()[4]))
                        );
                        return Ok((played.clone(), after.clone()));
                    }
                }
                anyhow::ensure!(
                    !board.eq_ignore_ascii_case(STARTING_BOARD),
                    "New opening detected during promotion"
                );
                if !retried_pawn
                    && clicks == 0
                    && started.elapsed() >= Duration::from_millis(750)
                    && board.eq_ignore_ascii_case(placement(fen))
                    && turn_detector.and_then(|detector| read_turn(detector, &image)) == Some(true)
                {
                    retried_pawn = true;
                    println!("Promotion move was not accepted. Retrying the pawn move once.");
                    if let Err(error) = send_move(
                        &detection,
                        notation,
                        is_white_pov,
                        move_delay,
                        input_capture,
                    ) {
                        println!("Move click failed: {error:#}");
                    }
                }
            }
        }
        seen_picker = visible;
        if !waiting_notice && started.elapsed() >= Duration::from_secs(2) {
            println!(
                "Waiting for promotion. If the picker stays open, select {} in the game to resume.",
                piece_name(role)
            );
            waiting_notice = true;
        }
        anyhow::ensure!(
            last_board.elapsed() < Duration::from_secs(10),
            "Lost board during promotion"
        );
    }
}

fn queue_review(
    reviewer: &SyncSender<MoveReview>,
    id: u64,
    fen: String,
    played: String,
    depth: u32,
) {
    if reviewer
        .try_send(MoveReview {
            id,
            fen,
            played,
            depth,
        })
        .is_err()
    {
        println!("Move rating: {id} Unrated");
    }
}

fn read_turn(detector: &OsStr, image: &DynamicImage) -> Option<bool> {
    let mut png = Cursor::new(Vec::new());
    image.write_to(&mut png, ImageFormat::Png).ok()?;
    let mut child = Command::new("python3")
        .arg(detector)
        .arg("--stdin")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let wrote = child
        .stdin
        .take()
        .is_some_and(|mut stdin| stdin.write_all(png.get_ref()).is_ok());
    let output = child.wait_with_output().ok()?;
    if !wrote || !output.status.success() {
        return None;
    }
    match String::from_utf8_lossy(&output.stdout).trim() {
        "your_move" => Some(true),
        "opponent_move" => Some(false),
        _ => None,
    }
}

fn wait_for_stable_position(
    detection_level: &DetectionLevel,
    is_white_pov: bool,
    input_capture: &mut Box<dyn InputCaptureTrait>,
    chess_detector: &mut ChessDetection,
    screenshot_delay: Duration,
) -> Result<BoardFrame> {
    let mut previous = None;
    let mut last_board = Instant::now();
    loop {
        match take_board_frame(
            input_capture,
            chess_detector,
            is_white_pov,
            detection_level,
            None,
        ) {
            Ok(frame) => {
                last_board = Instant::now();
                if previous.as_ref().is_some_and(|board: &String| {
                    board == &frame.board
                        || (board.eq_ignore_ascii_case(STARTING_BOARD)
                            && frame.board.eq_ignore_ascii_case(STARTING_BOARD))
                }) {
                    return Ok(frame);
                }
                previous = Some(frame.board);
            }
            Err(error) => {
                anyhow::ensure!(
                    last_board.elapsed() < Duration::from_secs(10),
                    "No readable board: {error}"
                );
                previous = None;
                println!("Board not ready yet ({error}); retrying...");
            }
        }
        std::thread::sleep(screenshot_delay);
    }
}

fn wait_for_turn(
    current_board: &str,
    detection_level: &DetectionLevel,
    is_white_pov: bool,
    input_capture: &mut Box<dyn InputCaptureTrait>,
    chess_detector: &mut ChessDetection,
    screenshot_delay: Duration,
    recheck_after_change: bool,
    tracking: Option<&OpponentTurn>,
    turn_detector: Option<&OsStr>,
    player: &str,
) -> Result<NextTurn> {
    let mut last_board = Instant::now();
    let mut confirmed = false;
    let mut last_turn_check = None;
    let mut last_notice = None;
    let mut previous = None;
    loop {
        std::thread::sleep(screenshot_delay);
        let frame = match take_board_frame(
            input_capture,
            chess_detector,
            is_white_pov,
            detection_level,
            tracking,
        ) {
            Ok(frame) => {
                last_board = Instant::now();
                frame
            }
            Err(error) => {
                previous = None;
                anyhow::ensure!(
                    last_board.elapsed() < Duration::from_secs(10),
                    "Lost the board: {error}"
                );
                notice(
                    &mut last_notice,
                    &format!("Temporary board detection miss ({error}); retrying..."),
                );
                continue;
            }
        };

        let exact_repeat = previous.as_ref() == Some(&frame.board);
        let shape_repeat = previous
            .as_ref()
            .is_some_and(|board: &String| board.eq_ignore_ascii_case(&frame.board));
        previous = Some(frame.board.clone());

        if let Some(tracking) = tracking {
            if frame.board.eq_ignore_ascii_case(current_board) {
                if !confirmed && shape_repeat {
                    if let Some(sent) = &tracking.sent {
                        println!("Position: {current_board} {}", sent.notation);
                    }
                    confirmed = true;
                }
                continue;
            }
            if shape_repeat && frame.board.eq_ignore_ascii_case(STARTING_BOARD) {
                anyhow::bail!("New opening detected; resetting match tracking");
            }
            if let Some((played, after)) = matching_reply(&tracking.replies, &frame.board) {
                if shape_repeat || !recheck_after_change {
                    return Ok(NextTurn::Reply(frame, played.clone(), after.clone()));
                }
                continue;
            }
            if !shape_repeat {
                continue;
            }

            let rejected = tracking
                .sent
                .as_ref()
                .is_some_and(|sent| frame.board.eq_ignore_ascii_case(placement(&sent.before)));
            if rejected && tracking.sent.as_ref().is_some_and(|sent| sent.retried) {
                notice(
                    &mut last_notice,
                    "Game did not accept the retry; waiting for a board change.",
                );
                continue;
            }
            let rebuilt = format!("{} {player} - - 0 1", frame.board);
            let can_rebuild =
                exact_repeat && board_rules::plausible_recovery(&tracking.after_our_move, &rebuilt);
            let reply = if rejected {
                None
            } else {
                board_rules::reply_with_one_bad_square(
                    &tracking.after_our_move,
                    &tracking.replies,
                    &frame.board,
                )
            };
            if !rejected && !can_rebuild && reply.is_none() {
                notice(
                    &mut last_notice,
                    "Board change is uncertain; rechecking without reconnecting.",
                );
                continue;
            }

            if is_confirmed_turn(turn_detector, &frame, &mut last_turn_check) {
                return if rejected {
                    Ok(NextTurn::Retry(frame))
                } else if let Some((played, after)) = reply {
                    println!(
                        "Recovered a legal reply despite one unrelated square detection error."
                    );
                    Ok(NextTurn::Reply(frame, played.clone(), after.clone()))
                } else {
                    Ok(NextTurn::Resync(frame, rebuilt))
                };
            }
            notice(
                &mut last_notice,
                "Checking whose turn it is before recovering the board.",
            );
        } else if turn_detector.is_some() {
            if exact_repeat && is_confirmed_turn(turn_detector, &frame, &mut last_turn_check) {
                return Ok(NextTurn::Visible(frame));
            }
        } else if frame.board != current_board && (exact_repeat || !recheck_after_change) {
            return Ok(NextTurn::Visible(frame));
        }
    }
}

fn notice(last: &mut Option<Instant>, message: &str) {
    if last.is_none_or(|time| time.elapsed() >= Duration::from_secs(2)) {
        println!("{message}");
        *last = Some(Instant::now());
    }
}

fn is_confirmed_turn(
    detector: Option<&OsStr>,
    frame: &BoardFrame,
    last: &mut Option<Instant>,
) -> bool {
    let Some(detector) = detector else {
        return false;
    };
    if last.is_some_and(|time| time.elapsed() < Duration::from_millis(700)) {
        return false;
    }
    *last = Some(Instant::now());
    read_turn(detector, &frame.image) == Some(true)
}

fn take_board_frame(
    input_capture: &mut Box<dyn InputCaptureTrait>,
    chess_detector: &mut ChessDetection,
    is_white_pov: bool,
    detection_level: &DetectionLevel,
    tracking: Option<&OpponentTurn>,
) -> Result<BoardFrame> {
    let image = input_capture.screenshot()?;
    let primary = read_board(&image, chess_detector, is_white_pov, detection_level);
    let needs_refinement = match &primary {
        Err(_) => true,
        Ok((board, _)) => tracking.is_some_and(|tracking| {
            !board.eq_ignore_ascii_case(placement(&tracking.after_our_move))
                && matching_reply(&tracking.replies, board).is_none()
        }),
    };
    let reading = if needs_refinement && matches!(detection_level, DetectionLevel::Basic) {
        match read_board(
            &image,
            chess_detector,
            is_white_pov,
            &DetectionLevel::Refined,
        ) {
            Ok(refined)
                if primary.is_err()
                    || tracking.is_some_and(|turn| {
                        matching_reply(&turn.replies, &refined.0).is_some()
                    }) =>
            {
                Ok(refined)
            }
            _ => primary,
        }
    } else {
        primary
    };
    let (board, detection) = reading?;
    Ok(BoardFrame {
        image,
        board,
        detection,
    })
}

fn read_board(
    screenshot: &imageproc::image::DynamicImage,
    chess_detector: &mut ChessDetection,
    is_white_pov: bool,
    detection_level: &DetectionLevel,
) -> Result<(String, ArrayBase<OwnedRepr<f32>, IxDyn>)> {
    let detection = chess_detector
        .detect(screenshot, detection_level)
        .context("Detection failed")?
        .context("Board not found")?;
    let best_chessboard_match = get_best_chessboard_match(&detection)
        .context("Board not found")?
        .0;
    let fen = chess_detector.output_to_fen(
        &detection,
        (
            best_chessboard_match[0] as u32,
            best_chessboard_match[1] as u32,
        ),
        (
            best_chessboard_match[2] as u32,
            best_chessboard_match[3] as u32,
        ),
        is_white_pov,
    );
    anyhow::ensure!(
        fen.bytes()
            .filter(|&piece| matches!(piece, b'K' | b'k'))
            .count()
            == 2
            && fen
                .split('/')
                .next()
                .is_some_and(|rank| !rank.contains(['p', 'P']))
            && fen
                .split('/')
                .next_back()
                .is_some_and(|rank| !rank.contains(['p', 'P'])),
        "Incomplete or invalid board"
    );
    Ok((fen, detection))
}

fn capture_landing_square(fen: &str, notation: &str) -> Option<cozy_chess::Square> {
    let board = board_rules::parse(fen).ok()?;
    let movement = cozy_chess::util::parse_uci_move(&board, notation).ok()?;
    let capture = board.color_on(movement.to) == Some(!board.side_to_move());
    let en_passant = board.piece_on(movement.from) == Some(cozy_chess::Piece::Pawn)
        && movement.from.file() != movement.to.file()
        && board.piece_on(movement.to).is_none();
    (capture || en_passant).then_some(movement.to)
}

#[derive(Default)]
struct CommentEvidence<'a> {
    mate: Option<u32>,
    reply: Option<&'a str>,
    last_capture: Option<cozy_chess::Square>,
    only_hold: bool,
}

fn move_comment(before: &str, after: &str, notation: &str, evidence: CommentEvidence<'_>) -> Result<String> {
    use cozy_chess::{GameStatus, Piece, Rank};

    let result = board_rules::parse(after)?;
    if result.status() == GameStatus::Won {
        return Ok("CHECKMATE".into());
    }
    if let Some(distance) = evidence.mate.filter(|&n| n >= 2) {
        return Ok(format!("CHECKMATE in {distance}"));
    }
    if result.checkers().is_empty() && !result.generate_moves(|_| true) {
        return Ok("Stalemate · Draw".into());
    }
    if evidence.only_hold {
        return Ok("Only move that holds".into());
    }
    let board = board_rules::parse(before)?;
    let played = cozy_chess::util::parse_uci_move(&board, notation)
        .map_err(|_| anyhow::anyhow!("Invalid guide move"))?;
    let piece = board.piece_on(played.from).context("Missing guide piece")?;
    let to = played.to;
    let us = board.side_to_move();
    let enemy = result.side_to_move();
    let checking = !result.checkers().is_empty();
    let captured = board.piece_on(to).filter(|_| board.color_on(to) == Some(enemy));

    if let Some(role) = notation.as_bytes().get(4) {
        let name = piece_name(*role as char);
        return Ok(if checking {
            format!("Promote to {name} with check")
        } else {
            format!("Promote to {name}")
        });
    }
    // Cozy Chess represents castling as a king move onto its own rook.
    if piece == Piece::King && board.color_on(to) == Some(us) {
        let wing = if to.file() > played.from.file() { "kingside" } else { "queenside" };
        return Ok(format!("Castle {wing}{}", if checking { " with check" } else { "" }));
    }

    let occupied = result.occupied();
    let attacks = piece_attacks(piece, to, occupied, us);
    let targets = attacks & result.colors(enemy) & !result.pieces(Piece::Pawn);
    if piece == Piece::Queen && captured == Some(Piece::Queen)
        && evidence.reply
            .and_then(|uci| cozy_chess::util::parse_uci_move(&result, uci).ok())
            .is_some_and(|movement| movement.to == to && result.is_legal(movement))
    {
        return Ok(if checking { "Trade queens with check" } else { "Trade queens" }.into());
    }
    if let Some(role) = captured.filter(|_| evidence.last_capture == Some(to)) {
        let name = chess_piece_name(role);
        return Ok(format!("Recapture {name}{}", if checking { " with check" } else { "" }));
    }
    if let Some(comment) = defensive_comment(&board, &result, played) {
        return Ok(comment);
    }
    // Passing the opponent's turn here asks what happens if they ignore the
    // threat. It does not claim mate against every possible defense.
    if result.null_move().as_ref().is_some_and(has_mate_in_one) {
        return Ok("Threatens mate in 1".into());
    }
    if result.checkers().len() > 1 {
        return Ok("Double check · King must move".into());
    }
    if checking {
        let king = result.king(enemy);
        let through_king = piece_attacks(piece, to, occupied ^ king.bitboard(), us)
            & !attacks & result.colors(enemy);
        if result.checkers().has(to) && matches!(piece, Piece::Bishop | Piece::Rook | Piece::Queen) {
            for target in through_king {
                if cozy_chess::get_between_rays(to, target).has(king) {
                    if let Some(role @ (Piece::Queen | Piece::Rook)) = result.piece_on(target) {
                        let name = chess_piece_name(role);
                        return Ok(format!("Skewer · King in front of {name}"));
                    }
                }
            }
        }
        if !result.checkers().has(to) {
            return Ok("Discovered check · Opens a line to the king".into());
        }
    }
    if captured == Some(Piece::Queen) {
        return Ok(if checking { "Take queen with check" } else { "Capture queen" }.into());
    }
    if piece != Piece::King && targets.len() >= 2 {
        let label = match piece {
            Piece::Knight => "Knight fork",
            Piece::Pawn => "Pawn fork",
            _ if checking => "Fork with check",
            _ => "Double attack",
        };
        let names: Vec<_> = [Piece::King, Piece::Queen, Piece::Rook, Piece::Bishop, Piece::Knight]
            .into_iter()
            .flat_map(|role| (targets & result.pieces(role)).into_iter().map(move |_| chess_piece_name(role)))
            .take(2)
            .collect();
        if let [first, second] = names.as_slice() {
            let pair = if first == second { format!("two {first}s") } else { format!("{first} and {second}") };
            return Ok(format!("{label} · {pair}"));
        }
    }
    if checking {
        if result.generate_moves(|moves| {
            // Stop early once there is a reply other than moving the king.
            moves.piece != Piece::King && !moves.is_empty()
        }) {
            return Ok(if captured.is_some() { "Capture with check" } else { "Check" }.into());
        }
        return Ok("Check · King must move".into());
    }
    let mut choices = 0;
    board.generate_moves(|moves| {
        choices += moves.into_iter().take(2).count();
        choices > 1
    });
    if choices == 1 {
        return Ok("Only legal move".into());
    }
    if piece == Piece::Pawn && played.from.file() != to.file() && captured.is_none() {
        return Ok("En passant".into());
    }
    if !board.checkers().is_empty() {
        return Ok(if board.checkers().has(to) {
            "Capture the checker"
        } else if piece == Piece::King {
            "Escape check"
        } else {
            "Block check"
        }.into());
    }
    if matches!(piece, Piece::Bishop | Piece::Rook | Piece::Queen) {
        let between = cozy_chess::get_between_rays(to, result.king(enemy));
        let pinned = between & attacks & result.pinned() & result.colors(enemy);
        if let Some(target) = pinned.into_iter().next() {
            if let Some(role) = result.piece_on(target) {
                return Ok(format!("Pin {} to king", chess_piece_name(role)));
            }
        }
    }
    if !(targets & result.pieces(Piece::Queen)).is_empty() {
        return Ok("Attack queen".into());
    }
    if let Some(role) = captured {
        return Ok(format!("Capture {}", chess_piece_name(role)));
    }
    if piece == Piece::Pawn {
        let relevant = to.file().bitboard() | to.file().adjacent();
        let enemy_pawns = result.pieces(Piece::Pawn) & result.colors(enemy) & relevant;
        let passed = !enemy_pawns.into_iter().any(|pawn| pawn.rank().relative_to(us) > to.rank().relative_to(us));
        if passed && to.rank().relative_to(us) >= Rank::Fifth {
            return Ok(if to.rank().relative_to(us) == Rank::Seventh {
                "Passed pawn · One step from promotion"
            } else {
                "Advance a passed pawn"
            }.into());
        }
    }
    if piece == Piece::Rook && played.from.file() != to.file()
        && (result.pieces(Piece::Pawn) & to.file().bitboard()).is_empty()
    {
        return Ok(format!("Rook to the {}-file · Open file", to.file()));
    }
    if matches!(piece, Piece::Bishop | Piece::Knight)
        && played.from.rank().relative_to(us) == Rank::First
        && to.rank().relative_to(us) > Rank::First
    {
        return Ok(format!("Develop {}", chess_piece_name(piece)));
    }
    Ok(String::new())
}

fn has_mate_in_one(board: &cozy_chess::Board) -> bool {
    board.generate_moves(|moves| {
        moves.into_iter().any(|movement| {
            let mut next = board.clone();
            next.play_unchecked(movement);
            !next.checkers().is_empty() && !next.generate_moves(|_| true)
        })
    })
}

fn has_promotion(board: &cozy_chess::Board) -> bool {
    board.generate_moves(|moves| moves.into_iter().any(|movement| movement.promotion.is_some()))
}

fn can_capture(board: &cozy_chess::Board, square: cozy_chess::Square) -> bool {
    // In all callers the square contains an opposing piece, so a legal move
    // to it is a capture. This also rules out pinned attackers.
    board.generate_moves(|moves| moves.to.has(square))
}

fn has_capture_without_recapture(board: &cozy_chess::Board, square: cozy_chess::Square) -> bool {
    board.generate_moves(|moves| {
        moves.to.has(square) && moves.into_iter().filter(|movement| movement.to == square).any(|movement| {
            let mut next = board.clone();
            next.play_unchecked(movement);
            !can_capture(&next, square)
        })
    })
}

fn defensive_comment(
    before: &cozy_chess::Board,
    after: &cozy_chess::Board,
    played: cozy_chess::Move,
) -> Option<String> {
    use cozy_chess::Piece;

    // A null move lets us identify what the opponent could have done if
    // this side had ignored the threat.
    let threat = before.null_move()?;
    if has_promotion(&threat) && !has_promotion(after) {
        return Some("Stop promotion".into());
    }
    if has_mate_in_one(&threat) && !has_mate_in_one(after) {
        return Some("Prevent mate in 1".into());
    }

    let us = before.side_to_move();
    for role in [Piece::Queen, Piece::Rook, Piece::Knight, Piece::Bishop] {
        for from in before.pieces(role) & before.colors(us) {
            if !has_capture_without_recapture(&threat, from) {
                continue;
            }
            let to = if from == played.from { played.to } else { from };
            if after.color_on(to) != Some(us) || after.piece_on(to) != Some(role) {
                continue;
            }
            let name = chess_piece_name(role);
            if !can_capture(after, to) {
                return Some(format!("Save the {name}"));
            }
            if !has_capture_without_recapture(after, to) {
                return Some(format!("Defend the {name}"));
            }
        }
    }
    None
}

fn chess_piece_name(piece: cozy_chess::Piece) -> &'static str {
    use cozy_chess::Piece;
    match piece {
        Piece::Pawn => "pawn",
        Piece::Knight => "knight",
        Piece::Bishop => "bishop",
        Piece::Rook => "rook",
        Piece::Queen => "queen",
        Piece::King => "king",
    }
}

fn piece_attacks(
    piece: cozy_chess::Piece,
    square: cozy_chess::Square,
    blockers: cozy_chess::BitBoard,
    color: cozy_chess::Color,
) -> cozy_chess::BitBoard {
    use cozy_chess::*;
    match piece {
        Piece::Pawn => get_pawn_attacks(square, color),
        Piece::Knight => get_knight_moves(square),
        Piece::Bishop => get_bishop_moves(square, blockers),
        Piece::Rook => get_rook_moves(square, blockers),
        Piece::Queen => get_rook_moves(square, blockers) | get_bishop_moves(square, blockers),
        Piece::King => get_king_moves(square),
    }
}

fn guide_geometry(frame: &BoardFrame, notation: &str, white: bool) -> Result<[u32; 7]> {
    let (board, _) = get_best_chessboard_match(&frame.detection).context("Missing guide board")?;
    let origin = (board[0] as u32, board[1] as u32);
    let size = ((board[2] + board[3]) / 16.0).round() as u32;
    let (x, y) = notation_to_positions(origin, size, &notation[..2], white).context("Invalid source")?;
    let (tx, ty) = notation_to_positions(origin, size, &notation[2..4], white).context("Invalid target")?;
    Ok([x, y, tx, ty, size, frame.image.width(), frame.image.height()])
}

fn publish_guide(notation: &str, [x, y, tx, ty, size, width, height]: [u32; 7]) {
    println!("Guide: {notation} {x} {y} {tx} {ty} {size} {width} {height}");
}

// Only observe in guide mode. A quick opponent reply can arrive between captures.
fn wait_for_manual_move(
    initial: &BoardFrame,
    fen: &str,
    suggestion: &str,
    white: bool,
    input: &mut Box<dyn InputCaptureTrait>,
    detector: &mut ChessDetection,
    level: &DetectionLevel,
    delay: Duration,
) -> Result<(String, String, Option<NextTurn>)> {
    let choices = legal_replies(fen)?;
    let mut previous = String::new();
    let mut last_read = Instant::now();
    let mut last_matching_board = last_read;
    let mut uncertain_since = None;
    let mut recovery_frames = 0;
    let mut marker = guide_geometry(initial, suggestion, white)?;
    publish_guide(suggestion, marker);
    let mut showing = true;
    let hide_if_stale = |showing: &mut bool, uncertain_since: &mut Option<Instant>| {
        if *showing && uncertain_since.get_or_insert_with(Instant::now).elapsed() >= Duration::from_millis(450) {
            println!("Guide hidden");
            *showing = false;
        }
    };

    loop {
        std::thread::sleep(delay);
        let frame = match take_board_frame(input, detector, white, level, None) {
            Ok(frame) => frame,
            Err(error) => {
                hide_if_stale(&mut showing, &mut uncertain_since);
                recovery_frames = 0;
                previous.clear();
                anyhow::ensure!(last_read.elapsed() < Duration::from_secs(10), "Lost board: {error}");
                continue;
            }
        };
        last_read = Instant::now();
        if frame.board.eq_ignore_ascii_case(placement(fen)) {
            last_matching_board = last_read;
            uncertain_since = None;
            previous.clear();
            if !showing {
                recovery_frames += 1;
                if recovery_frames < 2 {
                    continue;
                }
            }
            let geometry = guide_geometry(&frame, suggestion, white)?;
            // Bounding boxes can wobble slightly even when the board is stationary.
            if !showing || geometry[5..] != marker[5..]
                || geometry[..5].iter().zip(marker).any(|(&new, old)| new.abs_diff(old) > 3)
            {
                publish_guide(suggestion, geometry);
                marker = geometry;
                showing = true;
            }
            continue;
        }
        if let Some((played, after)) = matching_reply(&choices, &frame.board) {
            println!("Guide hidden");
            return Ok((played.clone(), after.clone(), None));
        }
        hide_if_stale(&mut showing, &mut uncertain_since);
        recovery_frames = 0;
        if !previous.eq_ignore_ascii_case(&frame.board) {
            previous = frame.board;
            continue;
        }
        let mut found = None;
        for (played, after) in &choices {
            let replies = legal_replies(after)?;
            if let Some((reply, result)) = matching_reply(&replies, &frame.board) {
                if found.is_some() {
                    found = None;
                    break;
                }
                found = Some((played.clone(), after.clone(), reply.clone(), result.clone()));
            }
        }
        if let Some((played, after, reply, result)) = found {
            println!("Guide hidden");
            return Ok((played, after, Some(NextTurn::Reply(frame, reply, result))));
        }
        // A drag or animation can produce two similar incomplete frames.
        anyhow::ensure!(
            last_matching_board.elapsed() < Duration::from_secs(2),
            "Guide position changed, rereading board"
        );
    }
}

fn send_move(
    detection: &Detections,
    notation: &str,
    is_white_pov: bool,
    move_delay: f32,
    input_capture: &mut Box<dyn InputCaptureTrait>,
) -> Result<()> {
    let (board, _) = get_best_chessboard_match(detection).context("Board not found for move")?;
    let coordinates = (board[0] as u32, board[1] as u32);
    let tile_size = ((board[2] as u32 + board[3] as u32) / 2) / 8;
    click_notation(
        coordinates,
        tile_size,
        &notation[..2],
        is_white_pov,
        input_capture,
    )?;
    std::thread::sleep(Duration::from_secs_f32(move_delay));
    click_notation(
        coordinates,
        tile_size,
        &notation[2..4],
        is_white_pov,
        input_capture,
    )
}

fn click_notation(
    board_cords: (u32, u32),
    tile_size: u32,
    notation: &str,
    is_white_pov: bool,
    input_capture: &mut Box<dyn InputCaptureTrait>,
) -> Result<()> {
    let (x, y) = notation_to_positions(board_cords, tile_size, notation, is_white_pov)
        .context("Invalid notation")?;
    input_capture.click_at(x, y)?;
    Ok(())
}

fn notation_to_positions(
    board_cords: (u32, u32),
    tile_size: u32,
    notation: &str,
    is_white_pov: bool,
) -> Option<(u32, u32)> {
    if notation.len() != 2 {
        return None;
    }

    let file = notation.chars().nth(0)?;
    let rank = notation.chars().nth(1)?.to_digit(10)?;

    if !('a'..='h').contains(&file) || !(1..=8).contains(&rank) {
        return None;
    }

    let (board_start_x, board_start_y) = board_cords;
    let file_index = (file as u8 - b'a') as u32;

    let (file_pos, rank_pos) = if is_white_pov {
        (file_index, 8 - rank)
    } else {
        ((7 - file_index), rank - 1)
    };

    let x = board_start_x + (tile_size / 2) + (tile_size * file_pos);
    let y = board_start_y + (tile_size / 2) + (tile_size * rank_pos);

    Some((x, y))
}

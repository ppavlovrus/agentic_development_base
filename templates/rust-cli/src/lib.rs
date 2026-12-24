//! app — the rust-cli template: a single-binary CLI that talks to a JSON
//! REST API politely and stores what it finds as local files.
//!
//! The demo domain is a placeholder (`api.example.com`): a real project
//! replaces the models, endpoint paths, commands and fixtures, and keeps
//! the module layout and the politeness core.
//!
//! Module layout: [`config`] loads settings and credentials from the
//! environment, [`models`] holds the wire types, [`api`] owns every HTTP
//! call (sequential and throttled), [`store`] writes the `data/` output,
//! [`commands`] implements the subcommands.

#![expect(clippy::print_stdout, reason = "a console tool reports through stdout")]

pub mod api;
pub mod commands;
pub mod config;
pub mod models;
pub mod store;

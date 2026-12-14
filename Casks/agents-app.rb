# frozen_string_literal: true

cask "agents-app" do
  version "0.1.3"
  sha256 "0eea27e242d106ac6421665dd7c16a9573149dbe2ffba995cbd0eddea12e01f5"

  url "https://github.com/agents-tools/app/releases/download/v#{version}/Agents-App-#{version}-universal.zip"
  name "Agents App"
  desc "Manage agent skills and instructions"
  homepage "https://github.com/agents-tools/app"

  depends_on macos: :sequoia

  app "Agents App.app"
end

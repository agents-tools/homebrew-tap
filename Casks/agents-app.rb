# frozen_string_literal: true

cask "agents-app" do
  version "0.1.0"
  sha256 "c7247d75ca0bfb815e33cbc60a2e4b693719cbb68e51c31faf882502a4db96ad"

  url "https://github.com/agents-tools/app/releases/download/v#{version}/Agents-App-#{version}-universal.zip"
  name "Agents App"
  desc "Manage agent skills and instructions"
  homepage "https://github.com/agents-tools/app"

  depends_on macos: :sequoia

  app "Agents App.app"
end

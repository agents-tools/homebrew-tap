# frozen_string_literal: true

cask "agents-app" do
  version "0.1.2"
  sha256 "f2ca4f1934dd22e706c2427a5351fb12fe47e4bcfdc0ebea7ae7711f06c6e515"

  url "https://github.com/agents-tools/app/releases/download/v#{version}/Agents-App-#{version}-universal.zip"
  name "Agents App"
  desc "Manage agent skills and instructions"
  homepage "https://github.com/agents-tools/app"

  depends_on macos: :sequoia

  app "Agents App.app"
end

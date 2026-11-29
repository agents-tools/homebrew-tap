# frozen_string_literal: true

cask "agents-app" do
  version "0.1.1"
  sha256 "c062e700be359fc9e306e1267b212e005263c73f3a443dc8d8dd4f6bf83df7d5"

  url "https://github.com/agents-tools/app/releases/download/v#{version}/Agents-App-#{version}-universal.zip"
  name "Agents App"
  desc "Manage agent skills and instructions"
  homepage "https://github.com/agents-tools/app"

  depends_on macos: :sequoia

  app "Agents App.app"
end

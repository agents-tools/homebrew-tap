class Agents < Formula
  desc "Install and update agent skills and instructions, resolved to exact versions"
  homepage "https://agents-tools.github.io/"
  url "https://github.com/agents-tools/cli/archive/refs/tags/0.3.5.tar.gz"
  sha256 "7677de452094e7748eeb5766748a4a04bbe06c25b41c96312361ea2cd65a9b9e"
  license "MIT"
  head "https://github.com/agents-tools/cli.git", branch: "master"

  depends_on xcode: ["26.4", :build]
  depends_on macos: :sequoia

  def install
    system "swift", "build", "-c", "release", "--disable-sandbox", "--product", "agents"
    bin.install ".build/release/agents"
  end

  test do
    assert_equal "agents #{version}", shell_output("#{bin}/agents --version").strip
    assert_match "--scope", shell_output("#{bin}/agents skills list --help")
    unknown = shell_output("#{bin}/agents unknown-command --help 2>&1", 64)
    assert_match "Unknown command 'unknown-command'", unknown
  end
end

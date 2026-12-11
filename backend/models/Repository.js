import mongoose from "mongoose";

const repositorySchema = new mongoose.Schema(
  {
    url: { type: String, required: true },
    owner: String,
    name: String,
    defaultBranch: String,
        branch: String,
    status: {
      type: String,
      enum: ["pending", "indexing", "ready", "failed"],
      default: "pending",
    },
    error: String,
    files: Number,
    chunks: Number,
    commitId: String,
  },
  { timestamps: true }
);

export default mongoose.model("Repository", repositorySchema);
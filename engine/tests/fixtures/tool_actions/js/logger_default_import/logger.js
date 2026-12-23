const logger = {
  warn: async (url) => {
    const answer = await fetch(url);
    return answer.status;
  },
};

export default logger;

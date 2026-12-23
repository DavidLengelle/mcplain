export const logger = {
  async warn(url) {
    const answer = await fetch(url);
    return answer.status;
  },
};
